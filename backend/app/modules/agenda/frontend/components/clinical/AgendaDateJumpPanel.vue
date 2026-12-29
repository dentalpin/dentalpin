<script setup lang="ts">
/**
 * Body of the agenda "go to a date" control: quick shortcuts plus a
 * Monday-first month calendar. A dot marks days that already have
 * appointments (reuses `GET /agenda/professional-appointment-days`; if it
 * fails the dots are simply left out).
 */
import { intlLocale } from '~~/app/utils/intlLocale'
import { useProfessionalVisits } from '../../composables/useProfessionalVisits'
import {
  buildMonthGrid,
  jumpShortcuts,
  mondayOf,
  shiftMonth,
  startOfDay
} from '../../utils/dateJump'
import { formatLocalDate } from '../../utils/date'

const props = defineProps<{
  /** The clinic's today (wall-clock day). */
  today: Date
  /** First and last day of what the view currently shows. */
  rangeStart: Date
  rangeEnd: Date
  /** When set, dots only count these professionals (the agenda filter). */
  professionalIds?: string[]
}>()

const emit = defineEmits<{ select: [date: Date] }>()

const { t, locale } = useI18n()
const { fetchAppointmentDays } = useProfessionalVisits()

const view = ref({ year: props.rangeStart.getFullYear(), month: props.rangeStart.getMonth() })

const cells = computed(() => buildMonthGrid(view.value.year, view.value.month))
const shortcuts = computed(() => jumpShortcuts(props.today))
const todayKey = computed(() => formatLocalDate(startOfDay(props.today)))

const rangeStartKey = computed(() => formatLocalDate(props.rangeStart))
const rangeEndKey = computed(() => formatLocalDate(props.rangeEnd))
// Shortcuts light up when they land inside what the view already shows.
const activeShortcutId = computed(() => {
  const hit = shortcuts.value.find(s => s.date >= startOfDay(props.rangeStart) && s.date <= startOfDay(props.rangeEnd))
  return hit?.id ?? null
})

const monthLabel = computed(() =>
  new Date(view.value.year, view.value.month, 1).toLocaleDateString(intlLocale(locale.value), {
    month: 'long',
    year: 'numeric'
  })
)

const weekdayLabels = computed(() => {
  const monday = mondayOf(new Date(2024, 0, 3))
  return Array.from({ length: 7 }, (_, i) =>
    new Intl.DateTimeFormat(intlLocale(locale.value), { weekday: 'narrow' })
      .format(new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + i))
  )
})

function dayLabel(date: Date, hasAppointments: boolean): string {
  const base = date.toLocaleDateString(intlLocale(locale.value), {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric'
  })
  return hasAppointments ? `${base}, ${t('appointments.jump.withAppointments')}` : base
}

// ---- Days with appointments (dots) --------------------------------

const datesWithAppointments = ref<Set<string>>(new Set())
let requestVersion = 0

async function loadDots() {
  const version = ++requestVersion
  const first = cells.value[0]!.key
  const last = cells.value[cells.value.length - 1]!.key
  try {
    const rows = await fetchAppointmentDays({ start: first, end: last })
    if (version !== requestVersion) return
    const allowed = props.professionalIds ? new Set(props.professionalIds) : null
    datesWithAppointments.value = new Set(
      rows
        .filter(r => r.count > 0 && (!allowed || allowed.has(r.professional_id)))
        .map(r => r.date)
    )
  } catch {
    if (version === requestVersion) datesWithAppointments.value = new Set()
  }
}

watch(() => [view.value.year, view.value.month, props.professionalIds?.join(',')], loadDots, { immediate: true })

function goMonth(delta: number) {
  view.value = shiftMonth(view.value.year, view.value.month, delta)
}

function pick(date: Date) {
  emit('select', startOfDay(date))
}
</script>

<template>
  <div
    data-testid="agenda-date-jump-panel"
    class="flex flex-col gap-3 w-full"
  >
    <div class="flex flex-wrap gap-1.5">
      <button
        v-for="s in shortcuts"
        :key="s.id"
        type="button"
        :data-testid="`date-jump-${s.id}`"
        class="min-h-9 px-3 rounded-full text-ui font-medium border transition-colors"
        :class="activeShortcutId === s.id
          ? 'bg-[var(--color-primary)] text-white border-[var(--color-primary)]'
          : 'bg-surface text-[var(--color-primary-soft-text)] border-[var(--color-primary)]/60 hover:bg-[var(--color-primary-soft)]'"
        @click="pick(s.date)"
      >
        {{ t(`appointments.jump.${s.id}`) }}
      </button>
    </div>

    <div class="flex items-center justify-between">
      <UButton
        variant="outline"
        color="neutral"
        size="sm"
        icon="i-lucide-chevron-left"
        data-testid="date-jump-prev-month"
        :aria-label="t('appointments.jump.prevMonth')"
        @click="goMonth(-1)"
      />
      <span
        data-testid="date-jump-month"
        class="text-ui font-semibold text-default first-letter:uppercase"
      >
        {{ monthLabel }}
      </span>
      <UButton
        variant="outline"
        color="neutral"
        size="sm"
        icon="i-lucide-chevron-right"
        data-testid="date-jump-next-month"
        :aria-label="t('appointments.jump.nextMonth')"
        @click="goMonth(1)"
      />
    </div>

    <div class="grid grid-cols-7 gap-0.5 text-center">
      <span
        v-for="(w, i) in weekdayLabels"
        :key="`w${i}`"
        class="text-caption text-subtle py-1 uppercase"
      >
        {{ w }}
      </span>
      <button
        v-for="cell in cells"
        :key="cell.key"
        type="button"
        :data-testid="`date-jump-day-${cell.key}`"
        :aria-label="dayLabel(cell.date, datesWithAppointments.has(cell.key))"
        :aria-current="cell.key === todayKey ? 'date' : undefined"
        class="relative min-h-10 rounded-token-md text-ui tnum transition-colors"
        :class="[
          cell.key >= rangeStartKey && cell.key <= rangeEndKey
            ? 'bg-[var(--color-primary)] text-white font-semibold'
            : cell.inMonth ? 'text-default hover:bg-surface-muted' : 'text-default opacity-45 hover:bg-surface-muted',
          cell.key === todayKey && !(cell.key >= rangeStartKey && cell.key <= rangeEndKey)
            ? 'ring-1 ring-[var(--color-primary)]'
            : ''
        ]"
        @click="pick(cell.date)"
      >
        {{ cell.date.getDate() }}
        <span
          v-if="datesWithAppointments.has(cell.key)"
          data-testid="date-jump-dot"
          class="absolute bottom-1 left-1/2 -translate-x-1/2 size-1 rounded-full"
          :class="cell.key >= rangeStartKey && cell.key <= rangeEndKey ? 'bg-white' : 'bg-[var(--color-primary)]'"
        />
      </button>
    </div>

    <p class="text-caption text-subtle">
      {{ t('appointments.jump.legend') }}
    </p>
  </div>
</template>
