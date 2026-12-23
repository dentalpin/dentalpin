<script setup lang="ts">
import type { Professional } from '~~/app/types'
import { intlLocale } from '~~/app/utils/intlLocale'
import { formatLocalDate } from '../../utils/date'
import {
  formatVisitTimeRange,
  getContrastTextColor,
  useProfessionalVisits,
  type ProfessionalVisit
} from '../../composables/useProfessionalVisits'

interface ProfessionalWithColor extends Professional {
  color: string
}

interface CalendarCell {
  dateKey: string
  dayNumber: number
  inMonth: boolean
  isToday: boolean
}

const props = defineProps<{
  professionals: ProfessionalWithColor[]
  initialDate?: Date
}>()

const open = defineModel<boolean>('open', { default: false })

const emit = defineEmits<{
  saved: []
}>()

const { t, locale } = useI18n()
const toast = useToast()
const { fetchVisits, batchUpdateVisits } = useProfessionalVisits()

const selectedProfessionalId = ref<string>('')
const viewYear = ref<number>(new Date().getFullYear())
const viewMonth = ref<number>(new Date().getMonth()) // 0-indexed
const isLoadingMonth = ref(false)
const isSaving = ref(false)

// All visits loaded for the currently visible month (across ALL professionals)
const monthVisits = ref<ProfessionalVisit[]>([])

// Pending additions/removals for the selected professional (can span months)
const initialDatesForProf = ref<Set<string>>(new Set())
const draftDatesForProf = ref<Set<string>>(new Set())
const loadedMonthsForProf = ref<Set<string>>(new Set())

// Optional time range & note applied to newly added/updated days
const allDay = ref(true)
const startTime = ref('09:00')
const endTime = ref('14:00')
const note = ref('')

const selectedProfessional = computed(() =>
  props.professionals.find(p => p.id === selectedProfessionalId.value) ?? null
)

const professionalById = computed(() => {
  const map = new Map<string, ProfessionalWithColor>()
  for (const prof of props.professionals) {
    map.set(prof.id, prof)
  }
  return map
})

const monthKey = computed(() =>
  `${viewYear.value}-${String(viewMonth.value + 1).padStart(2, '0')}`
)

const monthLabel = computed(() => {
  const d = new Date(viewYear.value, viewMonth.value, 1)
  return new Intl.DateTimeFormat(intlLocale(locale.value), {
    month: 'long',
    year: 'numeric'
  }).format(d)
})

const weekdayHeaders = computed(() => {
  // Monday (2026-01-05) through Sunday (2026-01-11)
  const formatter = new Intl.DateTimeFormat(intlLocale(locale.value), { weekday: 'short' })
  return Array.from({ length: 7 }, (_, i) => formatter.format(new Date(2026, 0, 5 + i)))
})

const calendarCells = computed<CalendarCell[]>(() => {
  const firstOfMonth = new Date(viewYear.value, viewMonth.value, 1)
  const daysInMonth = new Date(viewYear.value, viewMonth.value + 1, 0).getDate()
  // Monday = 0 ... Sunday = 6
  const startOffset = (firstOfMonth.getDay() + 6) % 7
  const todayKey = formatLocalDate(new Date())

  const cells: CalendarCell[] = []
  // Leading days from previous month
  for (let i = startOffset - 1; i >= 0; i--) {
    const d = new Date(viewYear.value, viewMonth.value, -i)
    const dateKey = formatLocalDate(d)
    cells.push({
      dateKey,
      dayNumber: d.getDate(),
      inMonth: false,
      isToday: dateKey === todayKey
    })
  }
  // Days of current month
  for (let day = 1; day <= daysInMonth; day++) {
    const d = new Date(viewYear.value, viewMonth.value, day)
    const dateKey = formatLocalDate(d)
    cells.push({
      dateKey,
      dayNumber: day,
      inMonth: true,
      isToday: dateKey === todayKey
    })
  }
  // Trailing days to complete 7-col rows
  const remainder = cells.length % 7
  if (remainder > 0) {
    const needed = 7 - remainder
    for (let day = 1; day <= needed; day++) {
      const d = new Date(viewYear.value, viewMonth.value + 1, day)
      const dateKey = formatLocalDate(d)
      cells.push({
        dateKey,
        dayNumber: day,
        inMonth: false,
        isToday: dateKey === todayKey
      })
    }
  }
  return cells
})

// Other professionals' visits grouped by date for the visible month
const otherVisitsByDate = computed(() => {
  const map: Record<string, Array<{ id: string, name: string, color: string, times: string | null }>> = {}
  for (const visit of monthVisits.value) {
    if (visit.user_id === selectedProfessionalId.value) continue
    const prof = professionalById.value.get(visit.user_id)
    if (!prof) continue
    ;(map[visit.visit_date] ??= []).push({
      id: visit.id,
      name: `${prof.first_name ?? ''} ${prof.last_name ?? ''}`.trim(),
      color: prof.color,
      times: formatVisitTimeRange(visit.start_time, visit.end_time)
    })
  }
  return map
})

const datesToAdd = computed(() =>
  Array.from(draftDatesForProf.value)
    .filter(d => !initialDatesForProf.value.has(d))
    .sort()
)

const datesToRemove = computed(() =>
  Array.from(initialDatesForProf.value)
    .filter(d => !draftDatesForProf.value.has(d))
    .sort()
)

const hasTimeRangeError = computed(() => {
  if (allDay.value) return false
  return !startTime.value || !endTime.value || endTime.value <= startTime.value
})

const hasChanges = computed(() =>
  datesToAdd.value.length > 0 || datesToRemove.value.length > 0
)

const canSave = computed(() =>
  Boolean(selectedProfessionalId.value)
  && hasChanges.value
  && !hasTimeRangeError.value
  && !isSaving.value
)

function resetDraft() {
  initialDatesForProf.value = new Set()
  draftDatesForProf.value = new Set()
  loadedMonthsForProf.value = new Set()
  allDay.value = true
  startTime.value = '09:00'
  endTime.value = '14:00'
  note.value = ''
}

async function loadMonthVisits() {
  if (!open.value) return
  isLoadingMonth.value = true
  try {
    const start = formatLocalDate(new Date(viewYear.value, viewMonth.value, 1))
    const end = formatLocalDate(new Date(viewYear.value, viewMonth.value + 1, 0))
    const visits = await fetchVisits({ start, end })
    monthVisits.value = visits

    if (selectedProfessionalId.value && !loadedMonthsForProf.value.has(monthKey.value)) {
      const nextInitial = new Set(initialDatesForProf.value)
      const nextDraft = new Set(draftDatesForProf.value)
      for (const v of visits) {
        if (v.user_id === selectedProfessionalId.value) {
          nextInitial.add(v.visit_date)
          nextDraft.add(v.visit_date)
        }
      }
      initialDatesForProf.value = nextInitial
      draftDatesForProf.value = nextDraft
      loadedMonthsForProf.value = new Set([...loadedMonthsForProf.value, monthKey.value])
    }
  } finally {
    isLoadingMonth.value = false
  }
}

function selectProfessional(profId: string) {
  if (profId === selectedProfessionalId.value) return
  selectedProfessionalId.value = profId
  resetDraft()
  void loadMonthVisits()
}

function toggleDate(cell: CalendarCell) {
  if (!cell.inMonth || !selectedProfessionalId.value) return
  const next = new Set(draftDatesForProf.value)
  if (next.has(cell.dateKey)) {
    next.delete(cell.dateKey)
  } else {
    next.add(cell.dateKey)
  }
  draftDatesForProf.value = next
}

function prevMonth() {
  if (viewMonth.value === 0) {
    viewMonth.value = 11
    viewYear.value -= 1
  } else {
    viewMonth.value -= 1
  }
  void loadMonthVisits()
}

function nextMonth() {
  if (viewMonth.value === 11) {
    viewMonth.value = 0
    viewYear.value += 1
  } else {
    viewMonth.value += 1
  }
  void loadMonthVisits()
}

function goToCurrentMonth() {
  const now = new Date()
  viewYear.value = now.getFullYear()
  viewMonth.value = now.getMonth()
  void loadMonthVisits()
}

function cellButtonStyle(cell: CalendarCell) {
  if (!cell.inMonth || !draftDatesForProf.value.has(cell.dateKey) || !selectedProfessional.value) {
    return undefined
  }
  const bg = selectedProfessional.value.color
  return {
    backgroundColor: bg,
    color: getContrastTextColor(bg)
  }
}

function otherDotsTooltip(dateKey: string): string | undefined {
  const others = otherVisitsByDate.value[dateKey]
  if (!others?.length) return undefined
  return others
    .map(o => (o.times ? `${o.name} (${o.times})` : o.name))
    .join(' · ')
}

async function handleSave() {
  if (!canSave.value || !selectedProfessionalId.value) return
  isSaving.value = true
  try {
    await batchUpdateVisits({
      user_id: selectedProfessionalId.value,
      add_dates: datesToAdd.value,
      remove_dates: datesToRemove.value,
      start_time: allDay.value ? null : startTime.value,
      end_time: allDay.value ? null : endTime.value,
      note: note.value.trim() || null
    })
    toast.add({
      title: t('common.success'),
      description: t('appointments.visitDays.saved'),
      color: 'success'
    })
    emit('saved')
    open.value = false
  } catch {
    toast.add({
      title: t('common.error'),
      description: t('appointments.visitDays.saveError'),
      color: 'error'
    })
  } finally {
    isSaving.value = false
  }
}

watch(open, (isOpen) => {
  if (!isOpen) return
  const base = props.initialDate ?? new Date()
  viewYear.value = base.getFullYear()
  viewMonth.value = base.getMonth()
  if (!selectedProfessionalId.value && props.professionals.length > 0) {
    selectedProfessionalId.value = props.professionals[0]!.id
  }
  resetDraft()
  void loadMonthVisits()
})
</script>

<template>
  <UModal
    v-model:open="open"
    :title="t('appointments.visitDays.modalTitle')"
    :description="t('appointments.visitDays.modalSubtitle')"
    :ui="{ content: 'sm:max-w-lg' }"
  >
    <template #body>
      <div
        data-testid="visit-days-modal-body"
        class="flex flex-col gap-4"
      >
        <!-- Professional selector -->
        <div class="flex flex-col gap-1.5">
          <label class="text-caption font-medium text-muted">
            {{ t('appointments.professional') }}
          </label>
          <div
            v-if="professionals.length > 0"
            class="flex flex-wrap gap-1.5"
            role="radiogroup"
            :aria-label="t('appointments.professional')"
          >
            <button
              v-for="prof in professionals"
              :key="prof.id"
              type="button"
              role="radio"
              :aria-checked="selectedProfessionalId === prof.id"
              :data-testid="`visit-prof-${prof.id}`"
              class="inline-flex items-center gap-2 px-2.5 py-1.5 rounded-token-md text-ui border transition-colors cursor-pointer"
              :class="selectedProfessionalId === prof.id
                ? 'border-transparent font-semibold shadow-xs'
                : 'border-default bg-surface text-default hover:bg-surface-muted'"
              :style="selectedProfessionalId === prof.id
                ? { backgroundColor: prof.color, color: getContrastTextColor(prof.color) }
                : undefined"
              @click="selectProfessional(prof.id)"
            >
              <span
                class="w-2.5 h-2.5 rounded-full shrink-0"
                :style="{
                  backgroundColor: selectedProfessionalId === prof.id
                    ? getContrastTextColor(prof.color)
                    : prof.color
                }"
              />
              <span>{{ prof.first_name }} {{ prof.last_name }}</span>
            </button>
          </div>
          <p
            v-else
            class="text-caption text-muted"
          >
            {{ t('appointments.noProfessionals') }}
          </p>
        </div>

        <!-- Month navigation + mini calendar -->
        <div class="rounded-token-lg border border-default p-3 bg-surface">
          <div class="flex items-center justify-between gap-2 mb-2.5">
            <div class="flex items-center gap-1">
              <UButton
                data-testid="visit-days-prev-month"
                variant="ghost"
                color="neutral"
                size="xs"
                icon="i-lucide-chevron-left"
                :aria-label="t('common.previous')"
                @click="prevMonth"
              />
              <UButton
                data-testid="visit-days-next-month"
                variant="ghost"
                color="neutral"
                size="xs"
                icon="i-lucide-chevron-right"
                :aria-label="t('common.next')"
                @click="nextMonth"
              />
            </div>

            <span
              data-testid="visit-days-month-label"
              class="text-ui font-semibold text-default capitalize"
            >
              {{ monthLabel }}
            </span>

            <UButton
              variant="ghost"
              color="neutral"
              size="xs"
              @click="goToCurrentMonth"
            >
              {{ t('appointments.today') }}
            </UButton>
          </div>

          <!-- Weekday headers -->
          <div class="grid grid-cols-7 gap-1 mb-1 text-center">
            <span
              v-for="weekday in weekdayHeaders"
              :key="weekday"
              class="text-[11px] font-medium text-muted uppercase py-1"
            >
              {{ weekday }}
            </span>
          </div>

          <!-- Calendar grid -->
          <div
            data-testid="visit-days-grid"
            class="grid grid-cols-7 gap-1"
          >
            <button
              v-for="cell in calendarCells"
              :key="cell.dateKey"
              type="button"
              :disabled="!cell.inMonth || !selectedProfessionalId"
              :data-testid="cell.inMonth ? `visit-day-${cell.dateKey}` : undefined"
              :aria-pressed="cell.inMonth && draftDatesForProf.has(cell.dateKey)"
              :title="cell.inMonth ? otherDotsTooltip(cell.dateKey) : undefined"
              class="relative flex flex-col items-center justify-center h-11 rounded-token-md text-ui tnum transition-colors"
              :class="[
                !cell.inMonth
                  ? 'opacity-30 cursor-default text-muted'
                  : draftDatesForProf.has(cell.dateKey)
                    ? 'font-semibold shadow-xs cursor-pointer'
                    : 'text-default hover:bg-surface-muted cursor-pointer',
                cell.isToday && cell.inMonth && !draftDatesForProf.has(cell.dateKey)
                  ? 'ring-1 ring-[var(--color-primary)] font-semibold'
                  : ''
              ]"
              :style="cellButtonStyle(cell)"
              @click="toggleDate(cell)"
            >
              <span class="leading-none">{{ cell.dayNumber }}</span>
              <!-- Other professionals visiting this day -->
              <span
                v-if="cell.inMonth && (otherVisitsByDate[cell.dateKey]?.length ?? 0) > 0"
                class="flex items-center justify-center gap-0.5 mt-1"
              >
                <span
                  v-for="other in otherVisitsByDate[cell.dateKey]"
                  :key="other.id"
                  class="w-1.5 h-1.5 rounded-full ring-1 ring-white/70 dark:ring-slate-900/70"
                  :style="{ backgroundColor: other.color }"
                />
              </span>
            </button>
          </div>

          <div
            v-if="isLoadingMonth"
            class="mt-2 flex items-center justify-center text-caption text-muted gap-1.5"
          >
            <UIcon
              name="i-lucide-loader-2"
              class="w-3.5 h-3.5 animate-spin"
            />
            <span>{{ t('common.loading') }}</span>
          </div>
          <p
            v-else
            class="mt-2 text-caption text-muted"
          >
            {{ t('appointments.visitDays.hint') }}
          </p>
        </div>

        <!-- Optional hours -->
        <div class="flex flex-col gap-2">
          <UCheckbox
            v-model="allDay"
            data-testid="visit-days-all-day"
            :label="t('appointments.visitDays.allDay')"
          />
          <div
            v-if="!allDay"
            class="grid grid-cols-2 gap-3"
          >
            <UFormField :label="t('appointments.visitDays.startTime')">
              <UInput
                v-model="startTime"
                data-testid="visit-days-start-time"
                type="time"
              />
            </UFormField>
            <UFormField :label="t('appointments.visitDays.endTime')">
              <UInput
                v-model="endTime"
                data-testid="visit-days-end-time"
                type="time"
              />
            </UFormField>
          </div>
          <p
            v-if="hasTimeRangeError"
            class="text-caption text-error"
          >
            {{ t('appointments.visitDays.invalidTimeRange') }}
          </p>
        </div>

        <!-- Optional note -->
        <UFormField :label="t('appointments.visitDays.note')">
          <UInput
            v-model="note"
            data-testid="visit-days-note"
            :maxlength="200"
            :placeholder="t('appointments.visitDays.notePlaceholder')"
          />
        </UFormField>

        <!-- Summary of pending changes -->
        <div
          v-if="hasChanges"
          data-testid="visit-days-summary"
          class="flex flex-wrap items-center gap-2 text-caption text-muted bg-surface-muted rounded-token-md px-3 py-2"
        >
          <span
            v-if="datesToAdd.length > 0"
            class="text-default font-medium"
          >
            {{ t('appointments.visitDays.pendingAdd', { count: datesToAdd.length }, datesToAdd.length) }}
          </span>
          <span
            v-if="datesToRemove.length > 0"
            class="text-error font-medium"
          >
            {{ t('appointments.visitDays.pendingRemove', { count: datesToRemove.length }, datesToRemove.length) }}
          </span>
        </div>
      </div>
    </template>

    <template #footer>
      <div class="flex items-center justify-end gap-2 w-full">
        <UButton
          variant="ghost"
          color="neutral"
          @click="open = false"
        >
          {{ t('common.cancel') }}
        </UButton>
        <UButton
          data-testid="visit-days-save-btn"
          color="primary"
          :loading="isSaving"
          :disabled="!canSave"
          @click="handleSave"
        >
          {{ t('common.save') }}
        </UButton>
      </div>
    </template>
  </UModal>
</template>
