<script setup lang="ts">
import { dateFromKey } from '../../utils/dateJump'
import type { Appointment, Professional } from '~~/app/types'
import type { BlockedSegment } from '../../composables/useBlockedSegments'
import type { VisitBadge } from '../../composables/useProfessionalVisits'
import type { OverlapLayoutResult } from '../../composables/calculateOverlapGroups'
import { getOverlapItemStyle, layoutOverlapGroups } from '../../composables/calculateOverlapGroups'
import { useAgendaZoom } from '../../composables/useAgendaZoom'
import { useAgendaNowLine } from '../../composables/useAgendaNowLine'
import { useGridColumnWidth } from '../../composables/useGridColumnWidth'
import {
  AGENDA_GUTTER_WIDTH,
  SLOT_MINUTES,
  SLOTS_PER_HOUR,
  appointmentClockTime,
  appointmentPatientLabel,
  formatGutterLabel,
  formatTimeRange,
  getSlotRowBorderClass,
  isCompactAppointmentCard
} from '../../utils/agendaGrid'
import { clinicNow } from '~~/app/utils/wallClock'
import { formatLocalDate } from '../../utils/date'
import { boundsCoveringAppointments, segmentsOnGrid } from '../../utils/calendarBounds'
import { addMinutesToClockTime, appointmentDurationMinutes } from '../../utils/appointmentTiming'
import { intlLocale } from '~~/app/utils/intlLocale'
import AgendaZoomControl from './AgendaZoomControl.vue'
import AgendaOverlapPopover from './AgendaOverlapPopover.vue'
import AppointmentHoverCard from './AppointmentHoverCard.vue'
import { useAppointmentHoverCard } from '../../composables/useAppointmentHoverCard'

const notesIndicator = useAppointmentNotesIndicator()

interface ProfessionalWithColor extends Professional {
  color: string
}

const props = defineProps<{
  appointments: Appointment[]
  professionals: ProfessionalWithColor[]
  visibleProfessionals?: ProfessionalWithColor[]
  visitBadges?: Record<string, VisitBadge>
  currentDate: Date
  isLoading?: boolean
  highlightedAppointmentId?: string | null
}>()

const displayedProfessionals = computed(() =>
  props.visibleProfessionals && props.visibleProfessionals.length > 0
    ? props.visibleProfessionals
    : props.professionals
)

const emit = defineEmits<{
  'slot-click': [professionalId: string, time: string]
  'slot-drag-create': [professionalId: string, startTime: string, endTime: string]
  'appointment-click': [appointment: Appointment]
  'date-change': [date: Date]
  'jump-to-date': [date: Date]
  'appointment-move': [appointmentId: string, newProfessionalId: string, newStartTime: string, newEndTime: string]
  'appointment-resize': [appointmentId: string, newEndTime: string]
  'highlight-cleared': []
}>()

// Clear highlight after animation completes (5 seconds)
watch(() => props.highlightedAppointmentId, (newId) => {
  if (newId) {
    setTimeout(() => {
      emit('highlight-cleared')
    }, 5000)
  }
}, { immediate: true })

const { t, locale } = useI18n()
const { currentClinic } = useClinicState()

// Time slots configuration. Narrowed to actual clinic hours via
// schedules module; 8–21 fallback when that module is uninstalled.
// The grid then widens to cover any appointment in a shown column booked
// outside those hours (#1644).
const openBounds = ref({ startHour: 8, endHour: 21 })

const visibleBounds = computed(() => boundsCoveringAppointments(
  openBounds.value,
  displayedProfessionals.value.flatMap(p => appointmentsByProfId.value.get(p.id) ?? [])
))
const startHour = computed(() => visibleBounds.value.startHour)
const endHour = computed(() => visibleBounds.value.endHour)

const { compute: computeCalendarBounds } = useCalendarBounds()
// Segments are computed on a whole-day grid and shifted onto the visible
// one, so they stay aligned when the bounds widen.
const { compute: computeBlockedSegments } = useBlockedSegments({
  startHour: ref(0),
  endHour: ref(24),
  slotMinutes: SLOT_MINUTES
})

const blockedSegments = ref<BlockedSegment[]>([])
const visibleBlockedSegments = computed(() => segmentsOnGrid(blockedSegments.value, visibleBounds.value, SLOTS_PER_HOUR))

async function refreshAvailability() {
  openBounds.value = await computeCalendarBounds({ start: props.currentDate, end: props.currentDate })

  blockedSegments.value = await computeBlockedSegments({
    start: props.currentDate,
    end: props.currentDate,
    professionals: displayedProfessionals.value
  })
}

watch(
  () => [props.currentDate, displayedProfessionals.value.map(p => p.id).join(',')],
  () => { void refreshAvailability() },
  { immediate: true }
)

const { slotHeight, handleWheelZoom } = useAgendaZoom()
function getSlotHeight(): number {
  return slotHeight.value
}

const nowLine = useAgendaNowLine({
  startHour,
  endHour,
  slotHeight
})

// Single reactive row index for empty-grid hover feedback
const hoveredSlotIndex = ref<number | null>(null)

// Drag state
const dragState = ref<{
  type: 'move' | 'resize' | null
  appointmentId: string | null
  startY: number
  startX: number
  originalTop: number
  originalHeight: number
  originalProfessionalIndex: number
  currentProfessionalIndex: number
  currentTop: number
  currentHeight: number
  // Real length in minutes; a move keeps it, the slot height above is only visual (#1531).
  durationMinutes: number
} | null>(null)

// Create drag state (drag on empty slot to define duration)
const createDragState = ref<{
  professionalId: string
  professionalIndex: number
  startSlot: number
  currentSlot: number
  startY: number
} | null>(null)

const calendarRef = ref<HTMLElement | null>(null)
const gridContentRef = ref<HTMLElement | null>(null)
const wasDragging = ref(false)
const hasMoved = ref(false)

const isDragActive = computed(() => Boolean(dragState.value || createDragState.value))
const hoverCard = useAppointmentHoverCard({
  disabled: isDragActive,
  scrollContainerRef: calendarRef
})

const profCount = computed(() => displayedProfessionals.value.length)
const { columnWidthPx: profColumnWidth } = useGridColumnWidth(
  gridContentRef,
  profCount,
  AGENDA_GUTTER_WIDTH,
  200
)

const gridColumnsStyle = computed(() => ({
  gridTemplateColumns: `${AGENDA_GUTTER_WIDTH}px repeat(${displayedProfessionals.value.length}, minmax(0, 1fr))`
}))

onUnmounted(() => {
  document.removeEventListener('mousemove', handleDragMove)
  document.removeEventListener('mouseup', handleDragEnd)
})

// Generate time slots
const timeSlots = computed(() => {
  const slots: string[] = []
  for (let hour = startHour.value; hour < endHour.value; hour++) {
    for (let quarter = 0; quarter < SLOTS_PER_HOUR; quarter++) {
      const minutes = quarter * SLOT_MINUTES
      slots.push(`${hour.toString().padStart(2, '0')}:${minutes.toString().padStart(2, '0')}`)
    }
  }
  return slots
})

// Format date for header
const formattedDate = computed(() => {
  return props.currentDate.toLocaleDateString(intlLocale(locale.value), {
    weekday: 'long',
    year: 'numeric',
    month: 'long',
    day: 'numeric'
  })
})

// Check if current date is today (clinic wall-clock)
const isToday = computed(() => {
  return formatLocalDate(props.currentDate) === nowLine.todayDateKey.value
})

// Navigate days
function prevDay() {
  const newDate = new Date(props.currentDate)
  newDate.setDate(newDate.getDate() - 1)
  emit('date-change', newDate)
}

function nextDay() {
  const newDate = new Date(props.currentDate)
  newDate.setDate(newDate.getDate() + 1)
  emit('date-change', newDate)
}

function goToToday() {
  emit('date-change', clinicNow(currentClinic.value?.timezone))
}

// Calculate slot index from time string
function getSlotIndex(timeStr: string): number {
  const parts = timeStr.split(':').map(Number)
  const hours = parts[0] ?? 0
  const minutes = parts[1] ?? 0
  return (hours - startHour.value) * SLOTS_PER_HOUR + Math.floor(minutes / SLOT_MINUTES)
}

function slotIndexToTime(slotIndex: number): string {
  const totalMinutes = startHour.value * 60 + slotIndex * SLOT_MINUTES
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  return `${hours.toString().padStart(2, '0')}:${minutes.toString().padStart(2, '0')}`
}

function getAppointmentHeightPx(appointment: Appointment): number {
  if (dragState.value?.appointmentId === appointment.id) {
    return dragState.value.currentHeight
  }
  const startTime = appointmentClockTime(appointment.start_time)
  const endTime = appointmentClockTime(appointment.end_time)
  const startSlot = getSlotIndex(startTime)
  const endSlot = getSlotIndex(endTime)
  const spanSlots = Math.max(1, endSlot - startSlot)
  return spanSlots * getSlotHeight()
}

// Get appointment style
function getAppointmentStyle(appointment: Appointment): Record<string, string> {
  if (dragState.value?.appointmentId === appointment.id) {
    return {
      top: `${dragState.value.currentTop}px`,
      height: `${dragState.value.currentHeight}px`,
      minHeight: `${getSlotHeight()}px`,
      opacity: '0.85',
      zIndex: '20'
    }
  }

  const startTime = appointmentClockTime(appointment.start_time)
  const startSlot = getSlotIndex(startTime)
  const height = getAppointmentHeightPx(appointment)
  const topOffset = startSlot * getSlotHeight()

  return {
    top: `${topOffset}px`,
    height: `${height}px`,
    minHeight: `${getSlotHeight()}px`
  }
}

// Live time range label while moving or resizing an appointment
const dragPreviewRange = computed<string | null>(() => {
  const state = dragState.value
  if (!state || !state.appointmentId || !hasMoved.value) return null
  if (state.type === 'move') {
    const newStartSlot = Math.round(state.currentTop / getSlotHeight())
    const start = slotIndexToTime(newStartSlot)
    const end = addMinutesToClockTime(start, state.durationMinutes)
    return formatTimeRange(start, end)
  }
  if (state.type === 'resize') {
    const appointment = props.appointments.find(a => a.id === state.appointmentId)
    if (!appointment) return null
    const start = appointmentClockTime(appointment.start_time)
    const startSlot = getSlotIndex(start)
    const newEndSlot = startSlot + Math.round(state.currentHeight / getSlotHeight())
    return formatTimeRange(start, slotIndexToTime(newEndSlot))
  }
  return null
})

// Tint + rail for an appointment block (DESIGN §7.3): fill alpha 0.12, left border 3 px.
function getProfessionalFill(hex: string): Record<string, string> {
  const r = parseInt(hex.slice(1, 3), 16)
  const g = parseInt(hex.slice(3, 5), 16)
  const b = parseInt(hex.slice(5, 7), 16)
  return {
    backgroundColor: `rgba(${r}, ${g}, ${b}, 0.12)`,
    borderInlineStartColor: hex,
    borderInlineStartWidth: '3px'
  }
}

// Status styling — fill tinted from professional colour (inline), status modulates text/opacity.
function getStatusClass(status: Appointment['status']): string {
  const baseClass = 'bg-surface ring-1 ring-[var(--color-border)]'
  switch (status) {
    case 'scheduled':
    case 'confirmed':
      return `${baseClass} text-default`
    case 'checked_in':
    case 'in_treatment':
      return `${baseClass} text-default`
    case 'completed':
      return `${baseClass} text-muted opacity-70`
    case 'cancelled':
      return `${baseClass} text-subtle line-through opacity-50`
    case 'no_show':
      return `${baseClass} text-subtle opacity-60`
    default:
      return baseClass
  }
}

function getStatusIcon(status: Appointment['status']): string {
  switch (status) {
    case 'confirmed': return 'i-lucide-check'
    case 'checked_in': return 'i-lucide-door-open'
    case 'in_treatment': return 'i-lucide-stethoscope'
    case 'completed': return 'i-lucide-check-check'
    case 'cancelled': return 'i-lucide-x'
    case 'no_show': return 'i-lucide-user-x'
    default: return ''
  }
}

// Handle drag-to-create on empty slot
function startCreateDrag(professionalId: string, timeSlot: string, profIndex: number, event: MouseEvent) {
  if (dragState.value) return
  event.preventDefault()
  hoveredSlotIndex.value = null

  const startSlot = getSlotIndex(timeSlot)
  createDragState.value = {
    professionalId,
    professionalIndex: profIndex,
    startSlot,
    currentSlot: startSlot,
    startY: event.clientY
  }

  document.addEventListener('mousemove', handleDragMove)
  document.addEventListener('mouseup', handleDragEnd)
}

// Handle appointment click
function handleAppointmentClick(appointment: Appointment, event: Event) {
  if (dragState.value || wasDragging.value) return
  event.stopPropagation()
  emit('appointment-click', appointment)
}

// Drag handlers
function startDrag(appointment: Appointment, event: MouseEvent, type: 'move' | 'resize') {
  event.preventDefault()
  event.stopPropagation()
  hoveredSlotIndex.value = null
  hoverCard.close()

  const startTime = appointmentClockTime(appointment.start_time)
  const endTime = appointmentClockTime(appointment.end_time)
  const startSlot = getSlotIndex(startTime)
  const endSlot = getSlotIndex(endTime)
  const professionalIndex = displayedProfessionals.value.findIndex(p => p.id === appointment.professional_id)

  dragState.value = {
    type,
    appointmentId: appointment.id,
    startY: event.clientY,
    startX: event.clientX,
    originalTop: startSlot * getSlotHeight(),
    originalHeight: Math.max(1, endSlot - startSlot) * getSlotHeight(),
    originalProfessionalIndex: professionalIndex,
    currentProfessionalIndex: professionalIndex,
    currentTop: startSlot * getSlotHeight(),
    currentHeight: Math.max(1, endSlot - startSlot) * getSlotHeight(),
    durationMinutes: appointmentDurationMinutes(appointment)
  }

  document.addEventListener('mousemove', handleDragMove)
  document.addEventListener('mouseup', handleDragEnd)
}

function handleDragMove(event: MouseEvent) {
  if (createDragState.value) {
    const deltaY = event.clientY - createDragState.value.startY
    const slotDelta = Math.floor(deltaY / getSlotHeight())
    const maxSlot = (endHour.value - startHour.value) * SLOTS_PER_HOUR - 1
    createDragState.value.currentSlot = Math.max(
      createDragState.value.startSlot,
      Math.min(maxSlot, createDragState.value.startSlot + slotDelta)
    )
    return
  }

  if (!dragState.value) return

  const deltaY = event.clientY - dragState.value.startY
  const deltaX = event.clientX - dragState.value.startX

  if (Math.abs(deltaY) > 5 || Math.abs(deltaX) > 5) {
    hasMoved.value = true
  }

  if (dragState.value.type === 'resize') {
    const newHeight = Math.max(getSlotHeight(), dragState.value.originalHeight + deltaY)
    const slots = Math.round(newHeight / getSlotHeight())
    dragState.value.currentHeight = slots * getSlotHeight()
  } else if (dragState.value.type === 'move') {
    const newTop = Math.max(0, dragState.value.originalTop + deltaY)
    const slots = Math.round(newTop / getSlotHeight())
    const maxSlots = (endHour.value - startHour.value) * SLOTS_PER_HOUR - Math.max(1, Math.ceil(dragState.value.durationMinutes / SLOT_MINUTES))
    dragState.value.currentTop = Math.min(slots, maxSlots) * getSlotHeight()

    // Calculate professional change across visible columns
    if (calendarRef.value && displayedProfessionals.value.length > 1) {
      const totalWidth = Math.max(calendarRef.value.offsetWidth - AGENDA_GUTTER_WIDTH, 1)
      const columnWidth = totalWidth / displayedProfessionals.value.length
      const profDelta = Math.round(deltaX / columnWidth)
      const newProfIndex = Math.max(0, Math.min(displayedProfessionals.value.length - 1, dragState.value.originalProfessionalIndex + profDelta))
      dragState.value.currentProfessionalIndex = newProfIndex
    }
  }
}

function handleDragEnd() {
  document.removeEventListener('mousemove', handleDragMove)
  document.removeEventListener('mouseup', handleDragEnd)

  if (createDragState.value) {
    const { professionalId, startSlot, currentSlot } = createDragState.value
    createDragState.value = null
    const startTime = slotIndexToTime(startSlot)
    if (currentSlot > startSlot) {
      emit('slot-drag-create', professionalId, startTime, slotIndexToTime(currentSlot + 1))
    } else {
      emit('slot-click', professionalId, startTime)
    }
    return
  }

  if (hasMoved.value) {
    wasDragging.value = true
    setTimeout(() => {
      wasDragging.value = false
    }, 100)
  }
  hasMoved.value = false

  if (!dragState.value || !dragState.value.appointmentId) {
    dragState.value = null
    return
  }

  const appointment = props.appointments.find(a => a.id === dragState.value?.appointmentId)
  if (!appointment) {
    dragState.value = null
    return
  }

  if (dragState.value.type === 'resize') {
    const startTime = appointmentClockTime(appointment.start_time)
    const startSlot = getSlotIndex(startTime)
    const newEndSlot = startSlot + Math.round(dragState.value.currentHeight / getSlotHeight())
    const newEndTime = slotIndexToTime(newEndSlot)

    const oldEndTime = appointmentClockTime(appointment.end_time)
    if (newEndTime !== oldEndTime) {
      emit('appointment-resize', dragState.value.appointmentId, newEndTime)
    }
  } else if (dragState.value.type === 'move') {
    const newStartSlot = Math.round(dragState.value.currentTop / getSlotHeight())
    const newStartTime = slotIndexToTime(newStartSlot)
    // Keep the real duration, not the slot height (#1531).
    const newEndTime = addMinutesToClockTime(newStartTime, dragState.value.durationMinutes)
    const newProfessional = displayedProfessionals.value[dragState.value.currentProfessionalIndex]

    const oldStartTime = appointmentClockTime(appointment.start_time)
    const oldProfessionalId = appointment.professional_id

    if (newProfessional && (newStartTime !== oldStartTime || newProfessional.id !== oldProfessionalId)) {
      emit('appointment-move', dragState.value.appointmentId, newProfessional.id, newStartTime, newEndTime)
    }
  }

  dragState.value = null
}

// Pre-bucket the current day's appointments by professional id. One pass over
// props.appointments instead of N (one per professional column).
const appointmentsByProfId = computed(() => {
  const dateStr = formatLocalDate(props.currentDate)
  const map = new Map<string, Appointment[]>()
  for (const apt of props.appointments) {
    if (apt.status === 'cancelled') continue
    if (apt.start_time.split('T')[0] !== dateStr) continue
    const profId = apt.professional_id
    if (!profId) continue
    let bucket = map.get(profId)
    if (!bucket) {
      bucket = []
      map.set(profId, bucket)
    }
    bucket.push(apt)
  }
  return map
})

// Per-professional overlap layout (minimum card width + "+K" overflow groups)
const profOverlapLayouts = computed<Map<string, OverlapLayoutResult>>(() => {
  const map = new Map<string, OverlapLayoutResult>()
  for (const [profId, bucket] of appointmentsByProfId.value.entries()) {
    map.set(profId, layoutOverlapGroups(bucket, profColumnWidth.value))
  }
  return map
})

const overlapLayoutById = computed(() => {
  const map = new Map<string, ReturnType<typeof layoutOverlapGroups>['items'] extends Map<string, infer V> ? V : never>()
  for (const layout of profOverlapLayouts.value.values()) {
    layout.items.forEach((item, id) => map.set(id, item))
  }
  return map
})

function getOverlapStyle(appointment: Appointment): Record<string, string> {
  return getOverlapItemStyle(overlapLayoutById.value.get(appointment.id))
}

function isCardCompact(appointment: Appointment): boolean {
  const heightPx = getAppointmentHeightPx(appointment)
  const widthPx = overlapLayoutById.value.get(appointment.id)?.cardWidthPx ?? profColumnWidth.value
  return isCompactAppointmentCard(heightPx, widthPx)
}

// Day's visible appointments keyed by column index. Splits dragged appointment into target column.
const appointmentsByProfIndex = computed(() => {
  const map = new Map<number, Appointment[]>()
  const dragId = dragState.value?.appointmentId
  const dragType = dragState.value?.type
  const dragProfIdx = dragState.value?.currentProfessionalIndex
  for (let i = 0; i < displayedProfessionals.value.length; i++) {
    const profId = displayedProfessionals.value[i]!.id
    const visible = (appointmentsByProfId.value.get(profId) ?? []).filter((apt) => {
      const layout = overlapLayoutById.value.get(apt.id)
      return !layout?.hidden || dragId === apt.id
    })
    map.set(i, visible)
  }
  if (dragId && dragType === 'move' && typeof dragProfIdx === 'number') {
    const dragged = props.appointments.find(a => a.id === dragId)
    if (dragged) {
      const originalIdx = displayedProfessionals.value.findIndex(p => p.id === dragged.professional_id)
      if (originalIdx !== dragProfIdx) {
        const fromBucket = map.get(originalIdx)
        if (fromBucket) {
          const idx = fromBucket.findIndex(a => a.id === dragId)
          if (idx >= 0) fromBucket.splice(idx, 1)
        }
        const toBucket = map.get(dragProfIdx)
        if (toBucket) toBucket.push(dragged)
      }
    }
  }
  return map
})
</script>

<template>
  <div class="flex flex-col h-full">
    <!-- Header -->
    <div class="flex items-center justify-between gap-3 mb-4 flex-shrink-0">
      <div class="flex items-center gap-2">
        <UButton
          variant="outline"
          color="neutral"
          icon="i-lucide-chevron-left"
          :aria-label="t('common.previous')"
          @click="prevDay"
        />
        <UButton
          variant="outline"
          color="neutral"
          @click="goToToday"
        >
          {{ t('appointments.today') }}
        </UButton>
        <UButton
          variant="outline"
          color="neutral"
          icon="i-lucide-chevron-right"
          :aria-label="t('common.next')"
          @click="nextDay"
        />
      </div>

      <AgendaDateJump
        :label="formattedDate"
        :today="dateFromKey(nowLine.todayDateKey.value)"
        :range-start="currentDate"
        :range-end="currentDate"
        :professional-ids="displayedProfessionals.map(p => p.id)"
        label-class="text-h2 capitalize"
        :class="isToday ? 'text-[var(--color-primary-soft-text)]' : 'text-default'"
        @jump="emit('jump-to-date', $event)"
      />

      <AgendaZoomControl />
    </div>

    <!-- Loading -->
    <div
      v-if="isLoading"
      class="flex items-center justify-center py-12"
    >
      <UIcon
        name="i-lucide-loader-2"
        class="w-8 h-8 animate-spin"
        :style="{ color: 'var(--color-primary)' }"
      />
    </div>

    <!-- No professionals message -->
    <div
      v-else-if="displayedProfessionals.length === 0"
      class="flex items-center justify-center py-12 text-muted"
    >
      {{ t('appointments.noProfessionals') }}
    </div>

    <!-- Calendar grid -->
    <div
      v-else
      ref="calendarRef"
      class="flex-1 overflow-auto ring-1 ring-[var(--color-border)] rounded-token-lg"
      @wheel="handleWheelZoom"
    >
      <div
        ref="gridContentRef"
        class="min-w-[600px]"
        :style="{ minWidth: `${200 * displayedProfessionals.length + AGENDA_GUTTER_WIDTH}px` }"
      >
        <!-- Professional headers -->
        <div
          class="grid border-b border-default bg-surface-muted sticky top-0 z-30"
          :style="gridColumnsStyle"
        >
          <div class="p-2 text-center text-caption text-subtle border-e border-subtle" />
          <div
            v-for="prof in displayedProfessionals"
            :key="prof.id"
            data-testid="daily-professional-header"
            class="p-2 text-center border-e border-subtle last:border-e-0"
          >
            <div class="flex items-center justify-center gap-2">
              <span
                class="w-6 h-6 rounded-full flex items-center justify-center text-white text-[10px] font-semibold"
                :style="{ backgroundColor: prof.color }"
              >
                {{ prof.first_name.charAt(0) }}{{ prof.last_name.charAt(0) }}
              </span>
              <span class="text-ui text-default">
                {{ prof.first_name }} {{ prof.last_name }}
              </span>
            </div>
            <div
              v-if="visitBadges?.[prof.id]"
              data-testid="daily-visit-badge"
              class="mt-1.5 inline-flex items-center justify-center gap-1.5 px-2 py-0.5 rounded-md text-xs font-semibold shadow-xs max-w-full"
              :style="{
                backgroundColor: visitBadges[prof.id]!.color,
                color: visitBadges[prof.id]!.textColor
              }"
              :title="visitBadges[prof.id]!.note || undefined"
            >
              <UIcon
                name="i-lucide-calendar-check-2"
                class="w-3.5 h-3.5 shrink-0"
              />
              <span class="truncate">{{ t('appointments.visitDays.badgeLabel') }}</span>
              <span
                v-if="visitBadges[prof.id]!.times"
                class="opacity-90 font-normal shrink-0 tnum"
              >
                {{ visitBadges[prof.id]!.times }}
              </span>
            </div>
          </div>
        </div>

        <!-- Time rows -->
        <div
          class="relative"
          @mouseleave="hoveredSlotIndex = null"
        >
          <div
            v-for="(slot, slotIndex) in timeSlots"
            :key="slot"
            data-testid="agenda-time-row"
            class="grid transition-colors"
            :class="[
              getSlotRowBorderClass(slotIndex),
              hoveredSlotIndex === slotIndex ? 'bg-[var(--color-primary-soft)]/25' : ''
            ]"
            :style="{ ...gridColumnsStyle, height: `${slotHeight}px` }"
            @mouseenter="hoveredSlotIndex = slotIndex"
          >
            <div
              data-testid="agenda-gutter-label"
              :data-slot-time="slot"
              :data-hovered="hoveredSlotIndex === slotIndex ? 'true' : undefined"
              class="px-1.5 text-end border-e border-subtle flex items-center justify-end select-none"
            >
              <span
                class="tnum leading-none transition-colors"
                :class="hoveredSlotIndex === slotIndex
                  ? 'rounded px-1 py-0.5 bg-[var(--color-primary-soft)] text-[var(--color-primary-soft-text)] text-[11px] font-semibold'
                  : slotIndex % SLOTS_PER_HOUR === 0
                    ? 'text-xs font-medium text-default'
                    : slotIndex % SLOTS_PER_HOUR === 2
                      ? 'text-[10px] text-subtle'
                      : 'text-[10px] text-subtle opacity-55'"
              >
                {{ formatGutterLabel(slot, slotIndex, hoveredSlotIndex === slotIndex) }}
              </span>
            </div>
            <div
              v-for="(prof, profIdx) in displayedProfessionals"
              :key="`${prof.id}-${slot}`"
              class="border-e border-[var(--color-border-subtle)] last:border-e-0 cursor-cell hover:bg-[var(--color-primary-soft)]/45 transition-colors relative"
              @mousedown="startCreateDrag(prof.id, slot, profIdx, $event)"
            />
          </div>

          <!-- Current-time ("now") indicator across all professional columns -->
          <div
            v-if="nowLine.visible.value && isToday"
            data-testid="agenda-now-line"
            class="absolute end-0 pointer-events-none z-[15] flex items-center -translate-y-1/2"
            :style="{ top: `${nowLine.topPx.value}px`, insetInlineStart: `${AGENDA_GUTTER_WIDTH}px` }"
            :aria-label="t('appointments.nowLine', { time: nowLine.timeLabel.value })"
          >
            <span class="w-2.5 h-2.5 rounded-full bg-red-500 -ms-1.25 shrink-0 shadow-xs" />
            <span class="h-[2px] flex-1 bg-red-500" />
          </div>

          <!-- Appointments overlay -->
          <div class="absolute inset-0 pointer-events-none">
            <div
              class="grid h-full"
              :style="gridColumnsStyle"
            >
              <div class="border-e border-subtle" />

              <!-- Professional columns -->
              <div
                v-for="(prof, profIndex) in displayedProfessionals"
                :key="`appointments-${prof.id}`"
                class="relative border-e border-subtle last:border-e-0"
              >
                <!-- Blocked availability overlay (schedules module) -->
                <div
                  v-for="(seg, segIdx) in visibleBlockedSegments.filter(s => s.professionalId === prof.id)"
                  :key="`blocked-${prof.id}-${segIdx}`"
                  class="absolute inset-x-0 pointer-events-none z-[5] schedules-blocked"
                  :title="seg.reason || (seg.state === 'clinic_closed' ? t('appointments.freeSlots.clinicClosed') : t('appointments.freeSlots.professionalOff'))"
                  :style="{
                    top: `${seg.startSlot * getSlotHeight()}px`,
                    height: `${(seg.endSlot - seg.startSlot) * getSlotHeight()}px`
                  }"
                />

                <!-- Ghost block during drag-to-create -->
                <div
                  v-if="createDragState && createDragState.professionalIndex === profIndex"
                  data-testid="create-drag-preview"
                  class="absolute start-1 end-1 rounded border-2 border-dashed border-[var(--color-primary)] bg-[var(--color-primary-soft)] pointer-events-none z-20 flex items-start p-1"
                  :style="{
                    top: `${createDragState.startSlot * getSlotHeight()}px`,
                    height: `${Math.max(1, createDragState.currentSlot - createDragState.startSlot + 1) * getSlotHeight()}px`,
                    minHeight: `${getSlotHeight()}px`
                  }"
                >
                  <span
                    data-testid="drag-time-feedback"
                    class="text-[11px] text-[var(--color-primary-soft-text)] font-semibold leading-none tnum"
                  >
                    {{ formatTimeRange(slotIndexToTime(createDragState.startSlot), slotIndexToTime(createDragState.currentSlot + 1)) }}
                  </span>
                </div>

                <!-- Overflow "+K" pills for crowded overlap groups -->
                <AgendaOverlapPopover
                  v-for="overflow in profOverlapLayouts.get(prof.id)?.overflows ?? []"
                  :key="`overflow-${prof.id}-${overflow.groupId}`"
                  :appointments="overflow.hiddenAppointments"
                  :top-px="getSlotIndex(overflow.startTime) * getSlotHeight() + 2"
                  :get-accent-color="() => prof.color"
                  @select="(apt) => emit('appointment-click', apt)"
                />

                <div
                  v-for="appointment in (appointmentsByProfIndex.get(profIndex) ?? [])"
                  :key="appointment.id"
                  data-testid="agenda-appointment-card"
                  :data-compact="isCardCompact(appointment) ? 'true' : 'false'"
                  class="group absolute z-10 rounded pointer-events-auto select-none shadow-sm border-s-4"
                  :class="[
                    getStatusClass(appointment.status),
                    dragState?.appointmentId === appointment.id ? 'cursor-grabbing ring-2 ring-primary-500 overflow-visible' : 'cursor-grab overflow-hidden hover:ring-2 hover:ring-primary-500',
                    highlightedAppointmentId === appointment.id ? 'ring-4 ring-warning-500 animate-pulse z-20' : ''
                  ]"
                  :style="{
                    ...getAppointmentStyle(appointment),
                    ...getOverlapStyle(appointment),
                    ...getProfessionalFill(prof.color)
                  }"
                  @click="handleAppointmentClick(appointment, $event)"
                  @mousedown="startDrag(appointment, $event, 'move')"
                  @mouseenter="hoverCard.onCardEnter(appointment, $event)"
                  @mouseleave="hoverCard.onCardLeave()"
                  @touchstart.passive="hoverCard.onTouchStart()"
                >
                  <!-- Drag/resize time feedback pill -->
                  <div
                    v-if="dragState?.appointmentId === appointment.id && dragPreviewRange"
                    data-testid="drag-time-feedback"
                    class="absolute -top-6 start-0 z-50 px-1.5 py-0.5 rounded bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900 text-[11px] font-semibold tnum shadow-sm whitespace-nowrap pointer-events-none"
                  >
                    {{ dragPreviewRange }}
                  </div>

                  <!-- Content -->
                  <div class="px-1.5 h-full flex flex-col justify-start py-0.5 relative overflow-hidden">
                    <!-- Quick-action dropdown (shown on hover) -->
                    <div
                      class="absolute top-0.5 end-0.5 opacity-0 group-hover:opacity-100 transition-opacity z-20"
                      @click.stop
                      @mousedown.stop
                      @mouseenter.stop="hoverCard.onCardLeave()"
                    >
                      <AppointmentQuickActions
                        :appointment="appointment"
                        dense
                      />
                    </div>

                    <template v-if="isCardCompact(appointment)">
                      <div class="flex items-center gap-1 min-w-0 leading-tight pe-5">
                        <span class="text-[11px] text-muted tnum shrink-0">
                          {{ appointmentClockTime(appointment.start_time) }}
                        </span>
                        <span class="text-xs font-medium truncate">
                          {{ appointmentPatientLabel(appointment, true, t('appointments.noPatient')) }}
                        </span>
                        <UIcon
                          v-if="notesIndicator.has(appointment.id)"
                          name="i-lucide-sticky-note"
                          class="w-3 h-3 flex-shrink-0 text-primary"
                          :title="t('appointments.hasNotes')"
                        />
                      </div>
                    </template>

                    <template v-else>
                      <div class="flex items-center gap-1 min-h-[18px] pe-6">
                        <UIcon
                          v-if="getStatusIcon(appointment.status)"
                          :name="getStatusIcon(appointment.status)"
                          class="w-3 h-3 flex-shrink-0"
                        />
                        <span class="text-[11px] text-muted tnum shrink-0">
                          {{ appointmentClockTime(appointment.start_time) }}
                        </span>
                        <span class="text-xs font-medium truncate">
                          {{ appointmentPatientLabel(appointment, false, t('appointments.noPatient')) }}
                        </span>
                        <UIcon
                          v-if="notesIndicator.has(appointment.id)"
                          name="i-lucide-sticky-note"
                          class="w-3 h-3 flex-shrink-0 text-primary"
                          :title="t('appointments.hasNotes')"
                        />
                      </div>
                      <div
                        v-if="appointment.treatment_type || appointment.cabinet"
                        class="text-xs opacity-60 truncate"
                      >
                        {{ appointment.cabinet }}{{ appointment.treatment_type ? `${appointment.cabinet ? ' · ' : ''}${appointment.treatment_type}` : '' }}
                      </div>
                    </template>
                  </div>

                  <!-- Resize handle -->
                  <div
                    class="absolute bottom-0 start-0 end-0 h-2 cursor-ns-resize hover:bg-black/10 dark:hover:bg-white/10 transition-colors"
                    @mousedown.stop="startDrag(appointment, $event, 'resize')"
                  >
                    <div class="absolute bottom-0.5 left-1/2 -translate-x-1/2 w-8 h-0.5 bg-current opacity-30 rounded" />
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <AppointmentHoverCard
      :open="hoverCard.isOpen.value"
      :appointment="hoverCard.activeAppointment.value"
      :anchor-rect="hoverCard.anchorRect.value"
      :professional="hoverCard.activeAppointment.value ? (professionals.find(p => p.id === hoverCard.activeAppointment.value?.professional_id) ?? null) : null"
    />
  </div>
</template>

<style scoped>
.schedules-blocked {
  background-image: repeating-linear-gradient(
    45deg,
    rgba(148, 163, 184, 0.18),
    rgba(148, 163, 184, 0.18) 6px,
    rgba(148, 163, 184, 0.32) 6px,
    rgba(148, 163, 184, 0.32) 12px
  );
}
</style>
