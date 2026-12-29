<script setup lang="ts">
/**
 * Mobile agenda — single-track day view with explicit free slots.
 * Issue #61.
 *
 * Composes the week-strip date nav, the day summary (resource selector
 * + metrics + min-duration filter), and the timeline (busy/free/blocked
 * chronological list). Free slots are tappable and emit `free-slot-tap`
 * with a payload the parent can hand straight to the appointment
 * composer.
 */
import type { Appointment, Cabinet, Professional } from '~~/app/types'
import type {
  FreeSlotEntry,
  ResourceKind,
  ResourceRef,
  DayBounds
} from '../../composables/useFreeSlots'
import {
  computeDayBounds,
  useFreeSlots
} from '../../composables/useFreeSlots'
import type { AvailabilityPayload } from '../../composables/useScheduleAvailability'
import { useScheduleAvailability } from '../../composables/useScheduleAvailability'
import { useWeekAvailability } from '../../composables/useWeekAvailability'
import type { AvailabilityChip } from '../../composables/useWeekAvailability'
import type { VisitBadge } from '../../composables/useProfessionalVisits'
import { clinicNow, parseWallClock } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'
import AgendaDateJump from './AgendaDateJump.vue'
import { formatMobileHeaderDate } from '../../utils/date'
import { evaluateSwipeGesture, freeSlotKey } from '../../utils/mobileAgenda'

interface ProfessionalWithColor extends Professional {
  color: string
}

const props = defineProps<{
  appointments: readonly Appointment[]
  professionals: ProfessionalWithColor[]
  visibleProfessionals?: ProfessionalWithColor[]
  cabinets: Cabinet[]
  visitBadgesByDate?: Record<string, VisitBadge[]>
  canManageVisitDays?: boolean
  currentDate: Date
  isLoading?: boolean
  highlightedAppointmentId?: string | null
}>()

const emit = defineEmits<{
  'appointment-click': [appointment: Appointment]
  'appointment-updated': []
  'date-change': [date: Date]
  'jump-to-date': [date: Date]
  'create-at': [date: Date]
  'free-slot-tap': [payload: { slot: FreeSlotEntry, resource: ResourceRef }]
  'highlight-cleared': []
  'open-visit-days': []
}>()

const { t, locale } = useI18n()
const auth = useAuth()
const clinic = useClinic()
const { fetch: fetchAvailability } = useScheduleAvailability()

const STORAGE_PREFIX = 'agenda:mobile:'

watch(() => props.highlightedAppointmentId, (newId) => {
  if (newId) setTimeout(() => emit('highlight-cleared'), 5000)
}, { immediate: true })

// ---- Resource selection (persisted) -------------------------------

const resourceKind = ref<ResourceKind>(loadKind())
const resourceId = ref<string | null>(null)

function readStorage(key: string): string | null {
  if (import.meta.server || typeof window === 'undefined') return null
  try {
    return typeof window.localStorage?.getItem === 'function'
      ? window.localStorage.getItem(key)
      : null
  } catch {
    return null
  }
}

function writeStorage(key: string, value: string): void {
  if (import.meta.server || typeof window === 'undefined') return
  try {
    if (typeof window.localStorage?.setItem === 'function') {
      window.localStorage.setItem(key, value)
    }
  } catch {
    // Ignore storage quota / private-mode errors
  }
}

function loadKind(): ResourceKind {
  const v = readStorage(STORAGE_PREFIX + 'resourceKind')
  return v === 'cabinet' ? 'cabinet' : 'professional'
}

function loadResourceId(kind: ResourceKind): string | null {
  return readStorage(STORAGE_PREFIX + 'resourceId:' + kind)
}

function persistResource() {
  writeStorage(STORAGE_PREFIX + 'resourceKind', resourceKind.value)
  if (resourceId.value) {
    writeStorage(
      STORAGE_PREFIX + 'resourceId:' + resourceKind.value,
      resourceId.value
    )
  }
}

function defaultProfessionalId(): string | null {
  if (props.professionals.length === 0) return null
  const stored = loadResourceId('professional')
  if (stored && props.professionals.some(p => p.id === stored)) return stored
  // Prefer current user when they are a professional.
  const me = auth.user.value?.id
  if (me && props.professionals.some(p => p.id === me)) return me
  // Otherwise alphabetically first.
  const sorted = [...props.professionals].sort((a, b) => {
    const an = `${a.first_name ?? ''} ${a.last_name ?? ''}`
    const bn = `${b.first_name ?? ''} ${b.last_name ?? ''}`
    return an.localeCompare(bn)
  })
  return sorted[0]?.id ?? null
}

function defaultCabinetId(): string | null {
  if (props.cabinets.length === 0) return null
  const stored = loadResourceId('cabinet')
  if (stored && props.cabinets.some(c => c.name === stored)) return stored
  const sorted = [...props.cabinets].sort((a, b) => (a.display_order ?? 0) - (b.display_order ?? 0))
  return sorted[0]?.name ?? null
}

watch(
  [resourceKind, () => props.professionals, () => props.cabinets],
  () => {
    if (resourceKind.value === 'professional') {
      const next = defaultProfessionalId()
      // Only override resourceId when current is invalid for new kind/list.
      if (!resourceId.value || !props.professionals.some(p => p.id === resourceId.value)) {
        resourceId.value = next
      }
    } else {
      const next = defaultCabinetId()
      if (!resourceId.value || !props.cabinets.some(c => c.name === resourceId.value)) {
        resourceId.value = next
      }
    }
    persistResource()
  },
  { immediate: true }
)

const resource = computed<ResourceRef | null>(() => {
  if (!resourceId.value) return null
  return { kind: resourceKind.value, id: resourceId.value }
})

function onSelectResource(payload: { kind: ResourceKind, id: string }) {
  resourceKind.value = payload.kind
  resourceId.value = payload.id
  persistResource()
}

function onUpdateResourceKind(kind: ResourceKind) {
  resourceKind.value = kind
  // Reset resourceId so the watcher above picks the default for the new kind.
  resourceId.value = kind === 'professional' ? defaultProfessionalId() : defaultCabinetId()
  persistResource()
}

function onUpdateResourceId(id: string) {
  resourceId.value = id
  persistResource()
}

// ---- Quick actions & Find-a-slot sheets (#1692) -------------------

const quickActionAppointment = ref<Appointment | null>(null)
const isQuickActionsOpen = ref(false)
const isFindSlotOpen = ref(false)
const highlightedSlotKey = ref<string | null>(null)
let slotHighlightTimer: ReturnType<typeof setTimeout> | null = null

const findSlotDefaultProfessionalId = computed<string | null>(() => {
  if (resourceKind.value === 'professional' && resourceId.value) {
    return resourceId.value
  }
  return defaultProfessionalId()
})

function onAppointmentCardTap(appointment: Appointment) {
  quickActionAppointment.value = appointment
  isQuickActionsOpen.value = true
}

function onSlotFound(payload: { date: Date, slot: FreeSlotEntry, professionalId: string }) {
  resourceKind.value = 'professional'
  resourceId.value = payload.professionalId
  persistResource()
  if (payload.slot.durationMin < minDurationMin.value) {
    onUpdateMinDuration(payload.slot.durationMin)
  }
  highlightedSlotKey.value = freeSlotKey(payload.slot.start, payload.slot.end)
  if (slotHighlightTimer !== null) clearTimeout(slotHighlightTimer)
  slotHighlightTimer = setTimeout(() => {
    highlightedSlotKey.value = null
  }, 10_000)
  emit('date-change', new Date(payload.date))
}

onBeforeUnmount(() => {
  if (slotHighlightTimer !== null) {
    clearTimeout(slotHighlightTimer)
    slotHighlightTimer = null
  }
})

// ---- Swipe left/right on timeline to change day (#1692) -----------

let touchStartX = 0
let touchStartY = 0
let trackingTouch = false

function onTimelineTouchStart(e: TouchEvent) {
  if (e.touches.length !== 1) {
    trackingTouch = false
    return
  }
  const touch = e.touches[0]
  if (!touch) return
  touchStartX = touch.clientX
  touchStartY = touch.clientY
  trackingTouch = true
}

function onTimelineTouchEnd(e: TouchEvent) {
  if (!trackingTouch) return
  trackingTouch = false
  const touch = e.changedTouches[0]
  if (!touch) return
  const dx = touch.clientX - touchStartX
  const dy = touch.clientY - touchStartY
  const dir = evaluateSwipeGesture(dx, dy)
  if (dir === 'next') shiftDay(1)
  else if (dir === 'prev') shiftDay(-1)
}

// ---- Min-duration filter (persisted) ------------------------------

const minDurationMin = ref<number>(loadMinDuration())

function loadMinDuration(): number {
  const raw = readStorage(STORAGE_PREFIX + 'minDurationMin')
  const n = raw ? Number.parseInt(raw, 10) : NaN
  return Number.isFinite(n) && n > 0 ? n : 20
}

function onUpdateMinDuration(value: number) {
  minDurationMin.value = value
  writeStorage(STORAGE_PREFIX + 'minDurationMin', String(value))
}

// ---- Availability fetch ------------------------------------------

const { load: loadWeekAvailability } = useWeekAvailability()
const weekChips = ref<Record<string, AvailabilityChip[]>>({})
const weeklyById = ref<Record<string, AvailabilityPayload | null>>({})
const clinicWeek = ref<AvailabilityPayload | null>(null)
let weekVersion = 0
function isoLocalDate(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}
const weekStart = computed(() => {
  const d = new Date(props.currentDate)
  d.setHours(0, 0, 0, 0)
  d.setDate(d.getDate() - (d.getDay() + 6) % 7)
  return isoLocalDate(d)
})
watch([weekStart, () => props.professionals], async () => {
  const version = ++weekVersion
  weekChips.value = {}
  weeklyById.value = {}
  clinicWeek.value = null
  const start = new Date(`${weekStart.value}T00:00:00`)
  const end = new Date(start)
  end.setDate(end.getDate() + 6)
  // Fetch every selectable resource once so switching tracks does not repeat calls.
  const [weekly, clinic] = await Promise.all([
    loadWeekAvailability(start, props.professionals),
    fetchAvailability({ start: weekStart.value, end: isoLocalDate(end) })
  ])
  if (version !== weekVersion) return
  weeklyById.value = weekly.byId
  clinicWeek.value = clinic
  weekChips.value = weekly.chips
}, { immediate: true })
const visibleDayChips = computed(() => {
  const visible = new Set((props.visibleProfessionals ?? props.professionals).map(p => p.id))
  return (weekChips.value[isoLocalDate(props.currentDate)] ?? []).filter(c => visible.has(c.id))
})
const availability = computed<AvailabilityPayload | null>(() => {
  const payload = resourceKind.value === 'professional' && resourceId.value
    ? weeklyById.value[resourceId.value]
    : clinicWeek.value
  if (!payload) return null
  const date = isoLocalDate(props.currentDate)
  return { ...payload, ranges: payload.ranges.filter(r => r.start.slice(0, 10) === date) }
})

// ---- Bounds (derive from availability open ranges; default 8–21) --

const bounds = computed<DayBounds>(() => computeDayBounds(availability.value))

// ---- Free-slot engine -------------------------------------------

const appointmentsRef = computed(() => props.appointments)

const { entries, summary } = useFreeSlots({
  appointments: appointmentsRef,
  availability,
  resource,
  date: toRef(() => props.currentDate),
  minDurationMin,
  bounds
})

function onFreeSlotTap(slot: FreeSlotEntry) {
  if (!resource.value) return
  emit('free-slot-tap', { slot, resource: resource.value })
}

// ---- Header / week strip ----------------------------------------

function isSameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear()
    && a.getMonth() === b.getMonth()
    && a.getDate() === b.getDate()
}

function getMonday(date: Date): Date {
  const d = new Date(date)
  const day = d.getDay()
  const diff = day === 0 ? -6 : 1 - day
  d.setDate(d.getDate() + diff)
  d.setHours(0, 0, 0, 0)
  return d
}

const weekDays = computed<Date[]>(() => {
  const start = getMonday(props.currentDate)
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(start)
    d.setDate(start.getDate() + i)
    return d
  })
})

const clinicTimeZone = computed(
  () => availability.value?.timezone ?? clinic.currentClinic.value?.timezone
)

function todayDate(): Date {
  return clinicNow(clinicTimeZone.value)
}

function formatWeekdayShort(date: Date): string {
  return new Intl.DateTimeFormat(intlLocale(locale.value), { weekday: 'narrow' }).format(date)
}

function formatHeaderDate(date: Date): string {
  return formatMobileHeaderDate(date, intlLocale(locale.value))
}

function countForDay(day: Date): number {
  return props.appointments.filter((apt) => {
    const d = parseWallClock(apt.start_time)
    return isSameDay(d, day) && apt.status !== 'cancelled'
  }).length
}

function dayAriaLabel(day: Date): string {
  const dateLabel = formatHeaderDate(day)
  const count = countForDay(day)
  if (count === 0) {
    return t('appointments.mobile.dayAriaEmpty', { date: dateLabel })
  }
  return t('appointments.mobile.dayAriaCount', { date: dateLabel, count }, count)
}

function shiftDay(days: number) {
  const next = new Date(props.currentDate)
  next.setDate(next.getDate() + days)
  emit('date-change', next)
}

function selectDay(d: Date) {
  if (!isSameDay(d, props.currentDate)) emit('date-change', new Date(d))
}

function isToday(d: Date): boolean {
  return isSameDay(d, todayDate())
}

const isViewingToday = computed(() => isToday(props.currentDate))

function jumpToToday() {
  emit('date-change', todayDate())
}

function createNow() {
  emit('create-at', new Date(props.currentDate))
}

const hasAnyEntry = computed(() => entries.value.length > 0)
</script>

<template>
  <div class="flex flex-col h-full w-full min-w-0">
    <!-- Sticky header: stacked date nav + 7-day strip + day summary -->
    <div
      data-testid="mobile-agenda-header"
      class="sticky top-0 z-20 flex flex-col w-full min-w-0 bg-surface border-b border-subtle"
    >
      <!-- Row 1: date navigation + visible Today button -->
      <div
        data-testid="mobile-date-nav"
        class="flex items-center justify-between gap-2 px-2 py-1.5 w-full min-w-0"
      >
        <div class="flex items-center gap-1 min-w-0 flex-1">
          <UButton
            variant="ghost"
            color="neutral"
            size="sm"
            icon="i-lucide-chevron-left"
            class="min-h-11 min-w-11 justify-center shrink-0"
            :aria-label="t('common.previous', 'Anterior')"
            @click="shiftDay(-1)"
          />
          <AgendaDateJump
            mobile
            test-id="mobile-header-date"
            class="flex-1 min-w-0"
            :label="formatHeaderDate(currentDate)"
            :today="todayDate()"
            :range-start="currentDate"
            :range-end="currentDate"
            :professional-ids="visibleProfessionals?.map(p => p.id)"
            label-class="text-ui font-semibold text-default whitespace-nowrap"
            @jump="emit('jump-to-date', $event)"
          />
          <UButton
            variant="ghost"
            color="neutral"
            size="sm"
            icon="i-lucide-chevron-right"
            class="min-h-11 min-w-11 justify-center shrink-0"
            :aria-label="t('common.next', 'Siguiente')"
            @click="shiftDay(1)"
          />
        </div>
        <div class="flex items-center gap-1 shrink-0">
          <UButton
            v-if="canManageVisitDays"
            data-testid="mobile-visit-days-btn"
            variant="ghost"
            color="neutral"
            size="sm"
            icon="i-lucide-calendar-check-2"
            class="min-h-11 min-w-11 justify-center shrink-0"
            :aria-label="t('appointments.visitDays.button')"
            @click="emit('open-visit-days')"
          />
          <UButton
            data-testid="mobile-today-btn"
            :variant="isViewingToday ? 'outline' : 'soft'"
            :color="isViewingToday ? 'neutral' : 'primary'"
            size="sm"
            class="min-h-11 px-3 shrink-0"
            @click="jumpToToday"
          >
            {{ t('appointments.today') }}
          </UButton>
        </div>
      </div>

      <!-- Row 2: full-width 7-day strip -->
      <div
        data-testid="mobile-week-strip"
        class="grid grid-cols-7 gap-1 px-2 pb-2 w-full"
      >
        <button
          v-for="d in weekDays"
          :key="isoLocalDate(d)"
          type="button"
          data-testid="mobile-week-day"
          :data-date="isoLocalDate(d)"
          :aria-pressed="isSameDay(d, currentDate)"
          :aria-current="isToday(d) ? 'date' : undefined"
          :aria-label="dayAriaLabel(d)"
          class="flex flex-col items-center justify-center gap-1 py-1.5 min-h-[60px] min-w-0 rounded-token-md transition-colors hover:bg-surface-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-primary)]"
          @click="selectDay(d)"
        >
          <span class="text-caption uppercase leading-none text-muted">
            {{ formatWeekdayShort(d) }}
          </span>
          <span
            data-testid="mobile-day-number"
            class="w-8 h-8 rounded-full inline-flex items-center justify-center text-ui tnum font-medium transition-colors"
            :class="[
              isSameDay(d, currentDate)
                ? 'bg-[var(--color-primary-soft-text)] text-white dark:bg-[var(--color-primary)] dark:text-slate-950 font-semibold'
                : isToday(d)
                  ? 'ring-2 ring-[var(--color-primary-soft-text)] text-[var(--color-primary-soft-text)] font-semibold'
                  : 'text-default',
              isSameDay(d, currentDate) && isToday(d)
                ? 'ring-2 ring-offset-1 ring-[var(--color-primary-soft-text)]'
                : ''
            ]"
          >
            {{ d.getDate() }}
          </span>
          <span
            class="flex items-center justify-center gap-0.5 h-2"
            aria-hidden="true"
          >
            <span
              v-for="visit in (visitBadgesByDate?.[isoLocalDate(d)] ?? []).slice(0, 3)"
              :key="visit.id"
              data-testid="mobile-visit-dot"
              class="w-2 h-2 rounded-full ring-1 ring-black/15 dark:ring-white/25"
              :style="{ backgroundColor: visit.color }"
            />
            <span
              v-if="countForDay(d) > 0 && !(visitBadgesByDate?.[isoLocalDate(d)]?.length)"
              data-testid="mobile-day-dot"
              class="w-1.5 h-1.5 rounded-full bg-[var(--color-primary-soft-text)]"
            />
          </span>
        </button>
      </div>

      <!-- Row 3: resource selector and filters -->
      <AppointmentMobileDaySummary
        :resource-kind="resourceKind"
        :resource-id="resourceId"
        :professionals="professionals"
        :cabinets="cabinets"
        :availability-chips="visibleDayChips"
        :visit-badges="visitBadgesByDate?.[isoLocalDate(currentDate)] ?? []"
        :summary="summary"
        :min-duration-min="minDurationMin"
        :is-loading="isLoading"
        @select-resource="onSelectResource"
        @update:resource-kind="onUpdateResourceKind"
        @update:resource-id="onUpdateResourceId"
        @update:min-duration-min="onUpdateMinDuration"
        @open-find-slot="isFindSlotOpen = true"
      />
    </div>

    <!-- Timeline body (supports horizontal swipe left/right to change day) -->
    <div
      data-testid="mobile-timeline-scroll"
      class="flex-1 overflow-y-auto pb-24"
      @touchstart.passive="onTimelineTouchStart"
      @touchend.passive="onTimelineTouchEnd"
    >
      <div
        v-if="isLoading"
        class="p-6 flex justify-center"
      >
        <UIcon
          name="i-lucide-loader-2"
          class="w-8 h-8 animate-spin"
          :style="{ color: 'var(--color-primary)' }"
        />
      </div>

      <div
        v-else-if="!resource"
        class="p-6 flex flex-col items-center gap-3 text-center"
      >
        <UIcon
          name="i-lucide-user-round-search"
          class="w-10 h-10 text-subtle"
        />
        <p class="text-ui text-muted">
          {{ resourceKind === 'professional'
            ? t('appointments.noProfessionals')
            : t('appointments.cabinetAssignment.unassigned') }}
        </p>
      </div>

      <div
        v-else-if="!hasAnyEntry"
        class="p-6 flex flex-col items-center gap-3 text-center"
      >
        <UIcon
          name="i-lucide-calendar-x"
          class="w-10 h-10 text-subtle"
        />
        <p class="text-ui text-muted">
          {{ t('appointments.emptyDay', 'No hay citas este día') }}
        </p>
        <UButton
          color="primary"
          variant="soft"
          icon="i-lucide-plus"
          @click="createNow"
        >
          {{ t('appointments.create') }}
        </UButton>
      </div>

      <AppointmentMobileTimeline
        v-else
        :entries="entries"
        :professionals="professionals"
        :current-date="currentDate"
        :timezone="clinicTimeZone"
        :filtered-by-single-professional="resourceKind === 'professional'"
        :cabinet-count="cabinets.length"
        :highlighted-appointment-id="highlightedAppointmentId"
        :highlighted-slot-key="highlightedSlotKey"
        @appointment-click="onAppointmentCardTap"
        @free-slot-tap="onFreeSlotTap"
      />
    </div>

    <!-- Quick actions bottom sheet (#1692) -->
    <AppointmentMobileQuickActionsSheet
      v-model:open="isQuickActionsOpen"
      :appointment="quickActionAppointment"
      @open-appointment="emit('appointment-click', $event)"
      @move-appointment="emit('appointment-click', $event)"
      @updated="emit('appointment-updated')"
    />

    <!-- Find a slot bottom sheet (#1692) -->
    <AppointmentMobileFindSlotSheet
      v-model:open="isFindSlotOpen"
      :professionals="professionals"
      :default-professional-id="findSlotDefaultProfessionalId"
      :timezone="clinicTimeZone"
      @found="onSlotFound"
    />

    <!-- FAB: create appointment -->
    <UButton
      class="fixed end-4 z-30 shadow-lg"
      :style="{ bottom: 'calc(1rem + env(safe-area-inset-bottom))' }"
      color="primary"
      size="lg"
      icon="i-lucide-plus"
      :aria-label="t('appointments.create')"
      @click="createNow"
    />
  </div>
</template>
