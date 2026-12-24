<script setup lang="ts">
/**
 * Mobile agenda timeline (#61 / #1692).
 *
 * Renders a chronological list of busy appointments, free-slot entries,
 * and blocked (off-hours / closed) bands for one resource on one day:
 *   - Cleaner cards: hides professional row when filtered to one
 *     professional, hides cabinet when clinic has ≤ 1 cabinet, hides
 *     default `scheduled` status, shows exceptional statuses as a
 *     coloured icon + label, shows 1-line patient name + 1-line treatment.
 *   - Short gaps (< 30 min) render as thin tappable rows; gaps ≥ 30 min
 *     keep the prominent bookable block.
 *   - On today, shows a thin red clinic-time "now" line updated every
 *     minute (read in `onMounted` to avoid hydration mismatch) and
 *     scrolls once to the entry containing now on initial open.
 */
import type { Appointment, Professional } from '~~/app/types'
import type { TimelineEntry, FreeSlotEntry, BusyEntry, BlockedEntry } from '../../composables/useFreeSlots'
import { formatDuration } from '../../composables/useFreeSlots'
import { useAppointmentStatus } from '../../composables/useAppointmentStatus'
import { clinicNow, parseWallClock } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'
import {
  findNowIndicatorPosition,
  formatAppointmentTreatment,
  freeSlotKey,
  isExceptionalStatus
} from '../../utils/mobileAgenda'

interface ProfessionalWithColor extends Professional {
  color: string
}

const props = defineProps<{
  entries: TimelineEntry[]
  professionals: ProfessionalWithColor[]
  currentDate?: Date
  timezone?: string | null
  filteredBySingleProfessional?: boolean
  cabinetCount?: number
  highlightedAppointmentId?: string | null
  highlightedSlotKey?: string | null
  /** Test hook for deterministic clock assertions. */
  nowOverride?: Date | null
}>()

const emit = defineEmits<{
  'appointment-click': [appointment: Appointment]
  'free-slot-tap': [slot: FreeSlotEntry]
}>()

const { t, locale } = useI18n()
const notesIndicator = useAppointmentNotesIndicator()
const { statusColour, statusIcon, statusLabel } = useAppointmentStatus()

const listEl = ref<HTMLUListElement | null>(null)
const hasAutoScrolled = ref(false)

// Hydration-safe clinic clock: starts null on SSR/initial hydration and
// populates in onMounted, updating every minute.
const clockNow = ref<Date | null>(null)
let nowTimer: ReturnType<typeof setInterval> | null = null

function tickNow() {
  clockNow.value = clinicNow(props.timezone)
}

onMounted(() => {
  tickNow()
  nowTimer = setInterval(tickNow, 60_000)
})

onBeforeUnmount(() => {
  if (nowTimer !== null) {
    clearInterval(nowTimer)
    nowTimer = null
  }
})

const effectiveNow = computed<Date | null>(() => props.nowOverride ?? clockNow.value)

function isSameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear()
    && a.getMonth() === b.getMonth()
    && a.getDate() === b.getDate()
}

const isViewingToday = computed(() => {
  if (!effectiveNow.value || !props.currentDate) return false
  return isSameDay(props.currentDate, effectiveNow.value)
})

const nowPosition = computed(() => {
  if (!isViewingToday.value) return null
  return findNowIndicatorPosition(props.entries, effectiveNow.value)
})

const nowTimeLabel = computed(() => {
  if (!effectiveNow.value) return ''
  return formatTime(effectiveNow.value)
})

// Auto-scroll once on open to the entry containing "now" (never on refreshes).
// Scroll only the inner timeline container (when it actually overflows) so
// we never scroll the outer document window past the sticky mobile header.
watch(
  [nowPosition, () => props.entries.length],
  async ([pos, len]) => {
    if (hasAutoScrolled.value || !pos || len === 0) return
    hasAutoScrolled.value = true
    await nextTick()
    const target = listEl.value?.querySelector(`[data-entry-index="${pos.index}"]`) as HTMLElement | null
    const scroller = listEl.value?.closest('[data-testid="mobile-timeline-scroll"]') as HTMLElement | null
    if (target && scroller && scroller.scrollHeight > scroller.clientHeight) {
      scroller.scrollTop = Math.max(0, target.offsetTop - Math.round(scroller.clientHeight / 3))
    }
  },
  { immediate: true }
)

// Scroll to a highlighted free slot returned by "Find a slot".
watch(
  [() => props.highlightedSlotKey, () => props.entries],
  async ([slotKey]) => {
    if (!slotKey) return
    await nextTick()
    const target = listEl.value?.querySelector(`[data-slot-key="${slotKey}"]`) as HTMLElement | null
    const scroller = listEl.value?.closest('[data-testid="mobile-timeline-scroll"]') as HTMLElement | null
    if (target && scroller && scroller.scrollHeight > scroller.clientHeight) {
      scroller.scrollTop = Math.max(0, target.offsetTop - Math.round(scroller.clientHeight / 3))
    }
  },
  { immediate: true }
)

function isFree(e: TimelineEntry): e is FreeSlotEntry {
  return e.type === 'free'
}
function isBusy(e: TimelineEntry): e is BusyEntry {
  return e.type === 'busy'
}
function isBlocked(e: TimelineEntry): e is BlockedEntry {
  return e.type === 'blocked'
}

function formatTime(d: Date): string {
  return d.toLocaleTimeString(intlLocale(locale.value), { hour: '2-digit', minute: '2-digit', hour12: false })
}

function professionalFor(id: string): ProfessionalWithColor | undefined {
  return props.professionals.find(p => p.id === id)
}

function professionalInitials(p: ProfessionalWithColor): string {
  return `${p.first_name?.[0] ?? ''}${p.last_name?.[0] ?? ''}`.toUpperCase()
}

function patientName(apt: Appointment): string {
  if (apt.patient) {
    const full = `${apt.patient.first_name ?? ''} ${apt.patient.last_name ?? ''}`.trim()
    return full || t('appointments.noPatient')
  }
  return t('appointments.noPatient')
}

function treatmentLabel(apt: Appointment): string {
  return formatAppointmentTreatment(apt, locale.value)
}

function busyDurationMin(apt: Appointment): number {
  return Math.round((parseWallClock(apt.end_time).getTime() - parseWallClock(apt.start_time).getTime()) / 60000)
}

function showProfessionalRow(apt: Appointment): boolean {
  if (props.filteredBySingleProfessional) return false
  return !!professionalFor(apt.professional_id)
}

function showCabinetChip(apt: Appointment): boolean {
  return !!apt.cabinet && (props.cabinetCount ?? 0) > 1
}

function showStatusBadge(apt: Appointment): boolean {
  return isExceptionalStatus(apt.status)
}

function isLargeFreeSlot(entry: FreeSlotEntry): boolean {
  return entry.qualifies && entry.durationMin >= 30
}

function isHighlightedSlot(entry: FreeSlotEntry): boolean {
  if (!props.highlightedSlotKey) return false
  return freeSlotKey(entry.start, entry.end) === props.highlightedSlotKey
}

function blockedLabel(e: BlockedEntry): string {
  if (e.reason === 'clinic_closed') return t('appointments.freeSlots.clinicClosed', 'Clínica cerrada')
  if (e.reason === 'on_break') return t('appointments.freeSlots.onBreak', 'Pausa')
  return t('appointments.freeSlots.professionalOff', 'No disponible')
}

function freeAriaLabel(e: FreeSlotEntry): string {
  return t('appointments.freeSlots.tapToBookAria', {
    duration: formatDuration(e.durationMin),
    time: formatTime(e.start)
  })
}

function entryKey(e: TimelineEntry, i: number): string {
  if (isBusy(e)) return `b-${e.appointment.id}`
  if (isFree(e)) return `f-${e.start.toISOString()}-${e.end.toISOString()}`
  return `x-${i}-${e.start.toISOString()}`
}
</script>

<template>
  <ul
    ref="listEl"
    class="divide-y divide-subtle"
  >
    <li
      v-for="(entry, i) in entries"
      :key="entryKey(entry, i)"
      :data-entry-index="i"
      class="relative"
    >
      <!-- Now line positioned at/before this entry (flow strip so it never overlaps card text) -->
      <div
        v-if="nowPosition && (nowPosition.kind === 'before' || nowPosition.kind === 'inside') && nowPosition.index === i"
        data-testid="mobile-now-line"
        class="pointer-events-none flex items-center gap-1.5 px-3 py-1 bg-red-50/70 dark:bg-red-950/30"
        aria-hidden="true"
      >
        <span class="w-14 text-end text-[11px] font-semibold text-red-600 dark:text-red-400 tnum shrink-0">
          {{ nowTimeLabel }}
        </span>
        <span class="w-2 h-2 rounded-full bg-red-500 shrink-0" />
        <span class="flex-1 h-0.5 bg-red-500" />
      </div>

      <!-- Busy appointment -->
      <button
        v-if="isBusy(entry)"
        type="button"
        data-testid="mobile-appointment-card"
        class="w-full flex items-start gap-3 px-3 py-3 text-start hover:bg-surface-muted transition-colors min-h-[60px]"
        :class="{ 'bg-[var(--color-primary-soft)]/30': entry.appointment.id === highlightedAppointmentId }"
        @click="emit('appointment-click', entry.appointment)"
      >
        <div class="flex flex-col items-end shrink-0 w-14 pt-0.5">
          <span class="text-ui font-semibold text-default tnum">
            {{ formatTime(entry.start) }}
          </span>
          <span
            data-testid="mobile-card-duration"
            class="text-caption text-muted tnum"
          >
            {{ busyDurationMin(entry.appointment) }}m
          </span>
        </div>
        <span
          class="w-1 self-stretch rounded-full shrink-0"
          :style="{ backgroundColor: professionalFor(entry.appointment.professional_id)?.color || 'var(--color-primary)' }"
        />
        <div class="flex-1 min-w-0 flex flex-col gap-0.5">
          <div class="flex items-center justify-between gap-2 min-w-0">
            <div class="flex items-center gap-1.5 min-w-0 flex-1">
              <span
                data-testid="mobile-card-patient"
                class="text-ui font-semibold text-default truncate"
              >
                {{ patientName(entry.appointment) }}
              </span>
              <UIcon
                v-if="notesIndicator.has(entry.appointment.id)"
                name="i-lucide-sticky-note"
                class="w-3.5 h-3.5 text-primary shrink-0"
                :title="t('appointments.hasNotes', 'Tiene notas')"
              />
            </div>
            <!-- Exceptional status only (scheduled hidden) -->
            <span
              v-if="showStatusBadge(entry.appointment)"
              data-testid="mobile-card-status"
              class="inline-flex items-center gap-1 text-caption font-medium shrink-0"
              :style="{ color: statusColour(entry.appointment.status) }"
            >
              <UIcon
                :name="statusIcon(entry.appointment.status)"
                class="w-3.5 h-3.5 shrink-0"
              />
              <span class="whitespace-nowrap">{{ statusLabel(entry.appointment.status) }}</span>
            </span>
          </div>

          <!-- Treatment / reason (1 line, ellipsis) -->
          <p
            v-if="treatmentLabel(entry.appointment)"
            data-testid="mobile-card-treatment"
            class="text-caption text-muted truncate"
          >
            {{ treatmentLabel(entry.appointment) }}
          </p>

          <!-- Meta row: professional (only when NOT filtered to 1 prof) & cabinet (only when >1 cabinet) -->
          <div
            v-if="showProfessionalRow(entry.appointment) || showCabinetChip(entry.appointment)"
            class="flex items-center gap-2 flex-wrap text-caption text-muted pt-0.5"
          >
            <span
              v-if="showProfessionalRow(entry.appointment)"
              data-testid="mobile-card-professional"
              class="inline-flex items-center gap-1 min-w-0"
            >
              <span
                class="inline-flex items-center justify-center w-4 h-4 rounded-full text-[9px] text-white font-medium shrink-0"
                :style="{ backgroundColor: professionalFor(entry.appointment.professional_id)?.color }"
              >
                {{ professionalInitials(professionalFor(entry.appointment.professional_id)!) }}
              </span>
              <span class="truncate">
                {{ professionalFor(entry.appointment.professional_id)?.first_name }}
                {{ professionalFor(entry.appointment.professional_id)?.last_name }}
              </span>
            </span>
            <span
              v-if="showCabinetChip(entry.appointment)"
              data-testid="mobile-card-cabinet"
              class="inline-flex items-center gap-1 shrink-0"
            >
              <UIcon
                name="i-lucide-door-open"
                class="w-3 h-3"
              />
              {{ entry.appointment.cabinet }}
            </span>
          </div>
        </div>
      </button>

      <!-- Free slot — large block (qualifying AND ≥ 30 min) -->
      <button
        v-else-if="isFree(entry) && isLargeFreeSlot(entry)"
        type="button"
        data-testid="mobile-free-slot-block"
        :data-slot-key="freeSlotKey(entry.start, entry.end)"
        class="group w-full flex items-stretch gap-3 px-3 py-3 text-start transition-colors min-h-[64px] bg-[var(--color-primary-soft)]/40 hover:bg-[var(--color-primary-soft)]/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-primary)]"
        :class="isHighlightedSlot(entry) ? 'ring-2 ring-inset ring-[var(--color-primary-soft-text)] bg-[var(--color-primary-soft)]/80' : ''"
        :aria-label="freeAriaLabel(entry)"
        @click="emit('free-slot-tap', entry)"
      >
        <div class="flex flex-col items-end shrink-0 w-14 self-center">
          <span class="text-ui font-semibold text-default tnum">
            {{ formatTime(entry.start) }}
          </span>
          <span class="text-caption text-muted tnum">
            {{ formatTime(entry.end) }}
          </span>
        </div>
        <span
          class="w-1 self-stretch rounded-full shrink-0 bg-[var(--color-primary-soft-text)]"
          aria-hidden="true"
        />
        <div class="flex-1 min-w-0 flex items-center justify-between gap-2">
          <div class="flex flex-col gap-0.5 min-w-0">
            <span class="text-ui font-semibold text-[var(--color-primary-soft-text)]">
              {{ formatDuration(entry.durationMin) }}
              <span class="text-default font-normal">
                {{ t('appointments.freeSlots.freeSuffix', 'libre') }}
              </span>
            </span>
            <span class="text-caption text-muted">
              {{ t('appointments.freeSlots.tapToBook', 'Tocar para reservar') }}
            </span>
          </div>
          <UIcon
            name="i-lucide-plus-circle"
            class="w-6 h-6 shrink-0 text-[var(--color-primary-soft-text)] group-hover:scale-110 transition-transform"
          />
        </div>
      </button>

      <!-- Free slot — lighter thin row (< 30 min or below min-duration) -->
      <button
        v-else-if="isFree(entry)"
        type="button"
        data-testid="mobile-free-slot-compact"
        :data-slot-key="freeSlotKey(entry.start, entry.end)"
        class="w-full flex items-center gap-3 px-3 py-2 text-start text-caption transition-colors min-h-11 hover:bg-surface-muted"
        :class="[
          entry.qualifies ? 'text-default bg-[var(--color-primary-soft)]/20' : 'text-muted',
          isHighlightedSlot(entry) ? 'ring-2 ring-inset ring-[var(--color-primary-soft-text)] bg-[var(--color-primary-soft)]/70' : ''
        ]"
        :aria-label="freeAriaLabel(entry)"
        @click="emit('free-slot-tap', entry)"
      >
        <span class="w-14 text-end tnum font-medium">{{ formatTime(entry.start) }}</span>
        <span class="flex-1 truncate">
          {{ formatDuration(entry.durationMin) }}
          {{ t('appointments.freeSlots.freeSuffix', 'libre') }}
        </span>
        <UIcon
          name="i-lucide-plus"
          class="w-4 h-4 shrink-0 text-[var(--color-primary-soft-text)]"
        />
      </button>

      <!-- Blocked range -->
      <div
        v-else-if="isBlocked(entry)"
        class="flex items-center gap-3 px-3 py-2 bg-surface-muted/40 text-caption text-muted"
      >
        <span class="w-14 text-end tnum">{{ formatTime(entry.start) }}</span>
        <UIcon
          v-if="entry.reason === 'clinic_closed'"
          name="i-lucide-lock"
          class="w-3.5 h-3.5"
        />
        <UIcon
          v-else
          name="i-lucide-moon"
          class="w-3.5 h-3.5"
        />
        <span class="flex-1 truncate">{{ blockedLabel(entry) }}</span>
        <span class="tnum">{{ formatTime(entry.end) }}</span>
      </div>

      <!-- Now line positioned AFTER the last entry -->
      <div
        v-if="nowPosition && nowPosition.kind === 'after' && nowPosition.index === i"
        data-testid="mobile-now-line"
        class="pointer-events-none flex items-center gap-1.5 px-3 py-1 bg-red-50/70 dark:bg-red-950/30"
        aria-hidden="true"
      >
        <span class="w-14 text-end text-[11px] font-semibold text-red-600 dark:text-red-400 tnum shrink-0">
          {{ nowTimeLabel }}
        </span>
        <span class="w-2 h-2 rounded-full bg-red-500 shrink-0" />
        <span class="flex-1 h-0.5 bg-red-500" />
      </div>
    </li>
  </ul>
</template>
