<script setup lang="ts">
import { addDays, dateFromKey } from '../../utils/dateJump'
import type { Appointment, Professional } from '~~/app/types'
import type { BlockedSegment } from '../../composables/useBlockedSegments'
import type { AvailabilityChip } from '../../composables/useWeekAvailability'
import type { VisitBadge } from '../../composables/useProfessionalVisits'
import type { OverlapLayoutResult } from '../../composables/calculateOverlapGroups'
import { useWeekAvailability } from '../../composables/useWeekAvailability'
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

interface Cabinet {
  name: string
  color: string
}

interface ProfessionalWithColor extends Professional {
  color: string
}

const props = defineProps<{
  appointments: Appointment[]
  cabinets?: Cabinet[]
  professionals?: ProfessionalWithColor[]
  visibleProfessionals?: ProfessionalWithColor[]
  singleProfessionalFilter?: boolean
  visitBadges?: Record<string, VisitBadge[]>
  currentWeekStart: Date
  isLoading?: boolean
  highlightedAppointmentId?: string | null
}>()

const emit = defineEmits<{
  'slot-click': [date: Date, time: string]
  'slot-drag-create': [date: Date, startTime: string, endTime: string]
  'appointment-click': [appointment: Appointment]
  'week-change': [weekStart: Date]
  'jump-to-date': [date: Date]
  'day-select': [date: Date]
  'appointment-move': [appointmentId: string, newDate: string, newStartTime: string, newEndTime: string]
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

// Time slots configuration. START_HOUR/END_HOUR default to 8–21 and
// get narrowed to the actual clinic opening hours when the schedules
// module is installed (the composable is 404-tolerant — if schedules
// is uninstalled it silently falls back to 8–21).
// The grid then widens to cover any appointment of the week booked
// outside those hours (#1644).
const openBounds = ref({ startHour: 8, endHour: 21 })

const weekDateKeys = computed(() => new Set(weekDays.value.map(formatLocalDate)))
const visibleBounds = computed(() => boundsCoveringAppointments(
  openBounds.value,
  props.appointments.filter(apt => apt.status !== 'cancelled' && weekDateKeys.value.has(apt.start_time.split('T')[0] ?? ''))
))
const startHour = computed(() => visibleBounds.value.startHour)
const endHour = computed(() => visibleBounds.value.endHour)

const { compute: computeCalendarBounds } = useCalendarBounds()
// Segments are computed on a whole-day grid and shifted onto the visible
// one, so they stay aligned when the bounds widen.
const { compute: computeBlockedSegments, rangesToSegments } = useBlockedSegments({
  startHour: ref(0),
  endHour: ref(24),
  slotMinutes: SLOT_MINUTES
})

const blockedSegments = ref<BlockedSegment[]>([])
const visibleBlockedSegments = computed(() => segmentsOnGrid(blockedSegments.value, visibleBounds.value, SLOTS_PER_HOUR))

const { load: loadWeekAvailability } = useWeekAvailability()
const availabilityChips = ref<Record<string, AvailabilityChip[]>>({})
let refreshVersion = 0
async function refreshBounds() {
  const version = ++refreshVersion
  availabilityChips.value = {}
  blockedSegments.value = []
  const start = new Date(props.currentWeekStart)
  const weekEnd = new Date(start)
  weekEnd.setDate(weekEnd.getDate() + 6)
  const visible = props.visibleProfessionals ?? []
  const [bounds, weekly] = await Promise.all([
    computeCalendarBounds({ start, end: weekEnd }),
    loadWeekAvailability(start, visible)
  ])
  if (version !== refreshVersion) return
  openBounds.value = bounds
  availabilityChips.value = weekly.chips
  const single = props.singleProfessionalFilter && visible.length === 1 ? visible[0] : undefined
  const segments = single
    ? rangesToSegments(weekly.byId[single.id]?.ranges ?? [], single.id)
    : await computeBlockedSegments({ start, end: weekEnd })
  if (version === refreshVersion) blockedSegments.value = segments
}

watch([() => props.currentWeekStart, () => props.visibleProfessionals, () => props.singleProfessionalFilter], () => {
  void refreshBounds()
}, { immediate: true })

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
  originalDayIndex: number
  currentDayIndex: number
  currentTop: number
  currentHeight: number
  // Real length in minutes; a move keeps it, the slot height above is only visual (#1531).
  durationMinutes: number
} | null>(null)

// Create drag state (drag on empty slot to define duration)
const createDragState = ref<{
  date: Date
  dayIndex: number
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

const dayCount = computed(() => 7)
const { columnWidthPx: dayColumnWidth } = useGridColumnWidth(
  gridContentRef,
  dayCount,
  AGENDA_GUTTER_WIDTH,
  140
)

const gridColumnsStyle = computed(() => ({
  gridTemplateColumns: `${AGENDA_GUTTER_WIDTH}px repeat(7, minmax(0, 1fr))`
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

// Generate days of the week
const weekDays = computed(() => {
  const days: Date[] = []
  for (let i = 0; i < 7; i++) {
    const day = new Date(props.currentWeekStart)
    day.setDate(day.getDate() + i)
    days.push(day)
  }
  return days
})

// Format day header
function formatDayHeader(date: Date): string {
  const dayName = date.toLocaleDateString(intlLocale(locale.value), { weekday: 'short' })
  const dayNum = date.getDate()
  return `${dayName} ${dayNum}`
}

// Check if date is today (clinic wall-clock)
function isToday(date: Date): boolean {
  return formatLocalDate(date) === nowLine.todayDateKey.value
}

// Navigate weeks
function prevWeek() {
  const newStart = new Date(props.currentWeekStart)
  newStart.setDate(newStart.getDate() - 7)
  emit('week-change', newStart)
}

function nextWeek() {
  const newStart = new Date(props.currentWeekStart)
  newStart.setDate(newStart.getDate() + 7)
  emit('week-change', newStart)
}

function goToToday() {
  const today = clinicNow(currentClinic.value?.timezone)
  const dayOfWeek = today.getDay()
  const diff = dayOfWeek === 0 ? -6 : 1 - dayOfWeek // Monday as start
  const monday = new Date(today)
  monday.setDate(today.getDate() + diff)
  monday.setHours(0, 0, 0, 0)
  emit('week-change', monday)
}

// Calculate appointment position and height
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

// Get the day index for drag preview
function getAppointmentDayIndex(appointment: Appointment): number {
  if (dragState.value?.appointmentId === appointment.id && dragState.value.type === 'move') {
    return dragState.value.currentDayIndex
  }
  const aptDate = appointment.start_time.split('T')[0]
  return weekDays.value.findIndex(d => formatLocalDate(d) === aptDate)
}

// Get cabinet color
function getCabinetColor(cabinetName: string | null): string {
  const cabinet = props.cabinets?.find(c => c.name === cabinetName)
  return cabinet?.color || '#6B7280' // Default gray
}

// Get professional by ID
function getProfessional(professionalId: string): ProfessionalWithColor | undefined {
  return props.professionals?.find(p => p.id === professionalId)
}

// Get professional initials
function getProfessionalInitials(professionalId: string): string {
  const prof = getProfessional(professionalId)
  if (!prof) return '?'
  const first = prof.first_name.charAt(0).toUpperCase()
  const last = prof.last_name.charAt(0).toUpperCase()
  return `${first}${last}`
}

// Get professional color
function getProfessionalColor(professionalId: string): string {
  const prof = getProfessional(professionalId)
  return prof?.color || '#6B7280'
}

// Get professional full name
function getProfessionalFullName(professionalId: string): string {
  const prof = getProfessional(professionalId)
  if (!prof) return 'Desconocido'
  return `${prof.first_name} ${prof.last_name}`
}

// Get appointment style with cabinet color
// Per DESIGN §7.3: fill at alpha 0.12 in cabinet colour, 3 px left border in full colour.
function getAppointmentColorStyle(appointment: Appointment): Record<string, string> {
  const color = getCabinetColor(appointment.cabinet)
  // Convert hex to rgba with alpha for fill tint
  const r = parseInt(color.slice(1, 3), 16)
  const g = parseInt(color.slice(3, 5), 16)
  const b = parseInt(color.slice(5, 7), 16)
  return {
    '--cabinet-color': color,
    'backgroundColor': `rgba(${r}, ${g}, ${b}, 0.12)`,
    'borderInlineStartColor': color,
    'borderInlineStartWidth': '3px'
  }
}

// Get status-based styling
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
    case 'confirmed':
      return 'i-lucide-check'
    case 'checked_in':
      return 'i-lucide-door-open'
    case 'in_treatment':
      return 'i-lucide-stethoscope'
    case 'completed':
      return 'i-lucide-check-check'
    case 'cancelled':
      return 'i-lucide-x'
    case 'no_show':
      return 'i-lucide-user-x'
    default:
      return ''
  }
}

// Handle drag-to-create on empty slot
function startCreateDrag(date: Date, timeSlot: string, dayIndex: number, event: MouseEvent) {
  if (dragState.value) return
  event.preventDefault()
  hoveredSlotIndex.value = null

  const startSlot = getSlotIndex(timeSlot)
  createDragState.value = {
    date,
    dayIndex,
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
  const aptDate = appointment.start_time.split('T')[0]
  const dayIndex = weekDays.value.findIndex(d => formatLocalDate(d) === aptDate)

  dragState.value = {
    type,
    appointmentId: appointment.id,
    startY: event.clientY,
    startX: event.clientX,
    originalTop: startSlot * getSlotHeight(),
    originalHeight: Math.max(1, endSlot - startSlot) * getSlotHeight(),
    originalDayIndex: dayIndex,
    currentDayIndex: dayIndex,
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

    if (calendarRef.value) {
      const totalWidth = Math.max(calendarRef.value.offsetWidth - AGENDA_GUTTER_WIDTH, 1)
      const columnWidth = totalWidth / 7
      const dayDelta = Math.round(deltaX / columnWidth)
      const newDayIndex = Math.max(0, Math.min(6, dragState.value.originalDayIndex + dayDelta))
      dragState.value.currentDayIndex = newDayIndex
    }
  }
}

function handleDragEnd() {
  document.removeEventListener('mousemove', handleDragMove)
  document.removeEventListener('mouseup', handleDragEnd)

  if (createDragState.value) {
    const { date, startSlot, currentSlot } = createDragState.value
    createDragState.value = null
    const startTime = slotIndexToTime(startSlot)
    if (currentSlot > startSlot) {
      emit('slot-drag-create', date, startTime, slotIndexToTime(currentSlot + 1))
    } else {
      emit('slot-click', date, startTime)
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
    const dayAtIndex = weekDays.value[dragState.value.currentDayIndex]
    const newDate = dayAtIndex ? formatLocalDate(dayAtIndex) : ''

    const oldDate = appointment.start_time.split('T')[0]
    const oldStartTime = appointmentClockTime(appointment.start_time)

    if (newDate !== oldDate || newStartTime !== oldStartTime) {
      emit('appointment-move', dragState.value.appointmentId, newDate, newStartTime, newEndTime)
    }
  }

  dragState.value = null
}

// Format week range for header
const weekRangeText = computed(() => {
  const start = props.currentWeekStart
  const end = new Date(start)
  end.setDate(end.getDate() + 6)

  const startStr = start.toLocaleDateString(intlLocale(locale.value), { month: 'short', day: 'numeric' })
  const endStr = end.toLocaleDateString(intlLocale(locale.value), { month: 'short', day: 'numeric', year: 'numeric' })

  return `${startStr} - ${endStr}`
})

// Per-day overlap layout (respects minimum card width and collapses excess into +K pills)
const dayOverlapLayouts = computed<OverlapLayoutResult[]>(() => {
  return weekDays.value.map((day) => {
    const dateStr = formatLocalDate(day)
    const dayAppointments = props.appointments.filter((apt) => {
      if (apt.status === 'cancelled') return false
      return apt.start_time.split('T')[0] === dateStr
    })
    return layoutOverlapGroups(dayAppointments, dayColumnWidth.value)
  })
})

const overlapLayoutById = computed(() => {
  const map = new Map<string, ReturnType<typeof layoutOverlapGroups>['items'] extends Map<string, infer V> ? V : never>()
  for (const layout of dayOverlapLayouts.value) {
    layout.items.forEach((item, id) => map.set(id, item))
  }
  return map
})

function getOverlapStyle(appointment: Appointment): Record<string, string> {
  return getOverlapItemStyle(overlapLayoutById.value.get(appointment.id))
}

function isCardCompact(appointment: Appointment): boolean {
  const heightPx = getAppointmentHeightPx(appointment)
  const widthPx = overlapLayoutById.value.get(appointment.id)?.cardWidthPx ?? dayColumnWidth.value
  return isCompactAppointmentCard(heightPx, widthPx)
}

function visibleAppointmentsForDay(dayIndex: number): Appointment[] {
  return props.appointments.filter((apt) => {
    if (apt.status === 'cancelled') return false
    if (getAppointmentDayIndex(apt) !== dayIndex) return false
    const layout = overlapLayoutById.value.get(apt.id)
    if (layout?.hidden && dragState.value?.appointmentId !== apt.id) return false
    return true
  })
}

function openDay(day: Date): void {
  emit('day-select', new Date(day))
}
</script>

<template>
  <div class="flex flex-col h-full">
    <!-- Calendar header -->
    <div class="flex items-center justify-between gap-3 mb-4 flex-shrink-0">
      <div class="flex items-center gap-2">
        <UButton
          variant="outline"
          color="neutral"
          icon="i-lucide-chevron-left"
          :aria-label="t('common.previous')"
          @click="prevWeek"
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
          @click="nextWeek"
        />
      </div>

      <AgendaDateJump
        :label="weekRangeText"
        :today="dateFromKey(nowLine.todayDateKey.value)"
        :range-start="currentWeekStart"
        :range-end="addDays(currentWeekStart, 6)"
        :professional-ids="visibleProfessionals?.map(p => p.id)"
        label-class="text-h2 text-default"
        @jump="emit('jump-to-date', $event)"
      />

      <AgendaZoomControl />
    </div>

    <!-- Loading overlay -->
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

    <!-- Calendar grid -->
    <div
      v-else
      ref="calendarRef"
      class="flex-1 overflow-auto ring-1 ring-[var(--color-border)] rounded-token-lg"
      @wheel="handleWheelZoom"
    >
      <div
        ref="gridContentRef"
        class="min-w-[800px]"
      >
        <!-- Day headers -->
        <div
          class="grid border-b border-default bg-surface-muted sticky top-0 z-30"
          :style="gridColumnsStyle"
        >
          <div class="p-2 text-center text-caption text-subtle border-e border-subtle">
            <!-- Empty -->
          </div>
          <div
            v-for="day in weekDays"
            :key="day.toISOString()"
            class="p-1.5 text-center border-e border-subtle last:border-e-0"
            :class="{ 'bg-[var(--color-primary-soft)]': isToday(day) }"
          >
            <button
              type="button"
              data-testid="week-day-header"
              class="inline-flex items-center justify-center rounded-md px-2 py-0.5 text-ui transition-colors cursor-pointer hover:bg-black/5 dark:hover:bg-white/10"
              :class="isToday(day) ? 'text-[var(--color-primary-soft-text)] font-semibold' : 'text-default'"
              :title="t('appointments.openDayView', { date: formatDayHeader(day) })"
              :aria-label="t('appointments.openDayView', { date: formatDayHeader(day) })"
              @click="openDay(day)"
            >
              {{ formatDayHeader(day) }}
            </button>
            <div
              v-for="visit in visitBadges?.[formatLocalDate(day)] ?? []"
              :key="visit.id"
              data-testid="week-visit-badge"
              class="mt-1 px-1.5 py-0.5 rounded-md text-xs font-semibold text-start shadow-xs flex items-center justify-between gap-1 leading-tight"
              :style="{ backgroundColor: visit.color, color: visit.textColor }"
              :title="visit.note || undefined"
            >
              <span class="truncate">{{ visit.name }}</span>
              <span
                v-if="visit.times"
                class="opacity-90 font-normal shrink-0 tnum text-[11px]"
              >
                {{ visit.times }}
              </span>
            </div>
            <div
              v-for="chip in availabilityChips[formatLocalDate(day)] ?? []"
              :key="chip.id"
              class="text-xs rounded px-1 mt-1 text-start break-words border-s-2"
              :style="{ borderColor: chip.color }"
            >
              {{ chip.name }} {{ chip.times }}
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
              v-for="(day, dayIdx) in weekDays"
              :key="`${day.toISOString()}-${slot}`"
              class="border-e border-[var(--color-border-subtle)] last:border-e-0 cursor-cell hover:bg-[var(--color-primary-soft)]/45 transition-colors relative"
              :class="{ 'bg-[var(--color-primary-soft)]/30': isToday(day) }"
              @mousedown="startCreateDrag(day, slot, dayIdx, $event)"
            />
          </div>

          <!-- Appointments overlay -->
          <div class="absolute inset-0 pointer-events-none">
            <div
              class="grid h-full"
              :style="gridColumnsStyle"
            >
              <!-- Time column spacer -->
              <div class="border-e border-default" />

              <!-- Day columns with appointments -->
              <div
                v-for="(day, dayIndex) in weekDays"
                :key="`appointments-${day.toISOString()}`"
                class="relative border-e border-subtle last:border-e-0"
              >
                <!-- Blocked availability overlay (schedules module) -->
                <div
                  v-for="(seg, segIdx) in visibleBlockedSegments.filter(s => s.dateKey === formatLocalDate(day))"
                  :key="`blocked-${day.toISOString()}-${segIdx}`"
                  class="absolute inset-x-0 pointer-events-none z-[5] schedules-blocked"
                  :title="seg.reason || (seg.state === 'clinic_closed' ? t('appointments.freeSlots.clinicClosed') : t('appointments.freeSlots.professionalOff'))"
                  :style="{
                    top: `${seg.startSlot * getSlotHeight()}px`,
                    height: `${(seg.endSlot - seg.startSlot) * getSlotHeight()}px`
                  }"
                />

                <!-- Current-time ("now") indicator -->
                <div
                  v-if="nowLine.visible.value && isToday(day)"
                  data-testid="agenda-now-line"
                  class="absolute inset-x-0 pointer-events-none z-[15] flex items-center -translate-y-1/2"
                  :style="{ top: `${nowLine.topPx.value}px` }"
                  :aria-label="t('appointments.nowLine', { time: nowLine.timeLabel.value })"
                >
                  <span class="w-2.5 h-2.5 rounded-full bg-red-500 -ms-1.25 shrink-0 shadow-xs" />
                  <span class="h-[2px] flex-1 bg-red-500" />
                </div>

                <!-- Ghost block during drag-to-create -->
                <div
                  v-if="createDragState && createDragState.dayIndex === dayIndex"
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
                  v-for="overflow in dayOverlapLayouts[dayIndex]?.overflows ?? []"
                  :key="`overflow-${dayIndex}-${overflow.groupId}`"
                  :appointments="overflow.hiddenAppointments"
                  :top-px="getSlotIndex(overflow.startTime) * getSlotHeight() + 2"
                  :get-accent-color="(apt) => getCabinetColor(apt.cabinet)"
                  @select="(apt) => emit('appointment-click', apt)"
                />

                <div
                  v-for="appointment in visibleAppointmentsForDay(dayIndex)"
                  :key="appointment.id"
                  data-testid="agenda-appointment-card"
                  :data-compact="isCardCompact(appointment) ? 'true' : 'false'"
                  class="group absolute z-10 rounded pointer-events-auto select-none shadow-sm"
                  :class="[
                    getStatusClass(appointment.status),
                    dragState?.appointmentId === appointment.id ? 'cursor-grabbing ring-2 ring-primary-500 overflow-visible' : 'cursor-grab overflow-hidden hover:ring-2 hover:ring-primary-500',
                    highlightedAppointmentId === appointment.id ? 'ring-4 ring-warning-500 animate-pulse z-20' : ''
                  ]"
                  :style="{ ...getAppointmentStyle(appointment), ...getAppointmentColorStyle(appointment), ...getOverlapStyle(appointment) }"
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
                    <!-- Professional badge (hidden on very compact cards to keep text legible) -->
                    <div
                      v-if="!isCardCompact(appointment) && professionals && professionals.length > 0"
                      class="absolute top-0.5 end-0.5 w-5 h-5 rounded-full flex items-center justify-center text-white text-[10px] font-bold shadow-sm"
                      :style="{ backgroundColor: getProfessionalColor(appointment.professional_id) }"
                      :title="getProfessionalFullName(appointment.professional_id)"
                    >
                      {{ getProfessionalInitials(appointment.professional_id) }}
                    </div>
                    <!-- Quick-action dropdown (shown on hover) -->
                    <div
                      class="absolute top-0.5 start-0.5 opacity-0 group-hover:opacity-100 transition-opacity z-20"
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
                      <div class="flex items-center gap-1 min-w-0 leading-tight">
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
                      <div class="flex items-center gap-1 min-h-[18px] pe-5 ps-5">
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
      :professional="hoverCard.activeAppointment.value ? (getProfessional(hoverCard.activeAppointment.value.professional_id) ?? null) : null"
      :cabinet-color="hoverCard.activeAppointment.value?.cabinet ? getCabinetColor(hoverCard.activeAppointment.value.cabinet) : null"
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
