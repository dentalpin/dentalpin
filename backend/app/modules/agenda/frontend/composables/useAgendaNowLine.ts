import type { Ref } from 'vue'
import { clinicNow } from '~~/app/utils/wallClock'
import { formatLocalDate } from '../utils/date'
import { SLOT_MINUTES } from '../utils/agendaGrid'

export interface NowLineState {
  visible: boolean
  topPx: number
  timeLabel: string
  dateKey: string
}

/**
 * Pure position calculator for the current-time indicator on a vertical
 * calendar grid. Accepts a clinic wall-clock `Date` (see `clinicNow`).
 */
export function computeNowLine(
  now: Date,
  startHour: number,
  endHour: number,
  slotHeight: number,
  slotMinutes: number = SLOT_MINUTES
): NowLineState {
  const hours = now.getHours()
  const minutes = now.getMinutes()
  const minutesSinceStart = (hours - startHour) * 60 + minutes
  const totalMinutes = (endHour - startHour) * 60
  const visible = totalMinutes > 0 && minutesSinceStart >= 0 && minutesSinceStart <= totalMinutes
  const topPx = (minutesSinceStart / slotMinutes) * slotHeight
  const timeLabel = `${hours.toString().padStart(2, '0')}:${minutes.toString().padStart(2, '0')}`
  const dateKey = formatLocalDate(now)

  return { visible, topPx, timeLabel, dateKey }
}

/**
 * Reactive current-time line updated every minute using the clinic's
 * configured wall-clock timezone.
 *
 * Hydration safety: `now` stays `null` during SSR and initial client
 * hydration and is populated only inside `onMounted`, preventing
 * server/client clock or timezone mismatches.
 */
export function useAgendaNowLine(options: {
  startHour: Readonly<Ref<number>>
  endHour: Readonly<Ref<number>>
  slotHeight: Readonly<Ref<number>>
  slotMinutes?: number
}) {
  const { currentClinic } = useClinicState()
  const slotMinutes = options.slotMinutes ?? SLOT_MINUTES

  function readNow(): Date {
    return clinicNow(currentClinic.value?.timezone)
  }

  const now = ref<Date | null>(null)
  let timer: ReturnType<typeof setInterval> | null = null

  function tick(): void {
    now.value = readNow()
  }

  onMounted(() => {
    tick()
    timer = setInterval(tick, 60_000)
  })

  onBeforeUnmount(() => {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
  })

  const state = computed<NowLineState>(() => {
    if (!now.value) {
      return { visible: false, topPx: 0, timeLabel: '', dateKey: '' }
    }
    return computeNowLine(
      now.value,
      options.startHour.value,
      options.endHour.value,
      options.slotHeight.value,
      slotMinutes
    )
  })

  return {
    now,
    state,
    visible: computed(() => state.value.visible),
    topPx: computed(() => state.value.topPx),
    timeLabel: computed(() => state.value.timeLabel),
    todayDateKey: computed(() => state.value.dateKey),
    refresh: tick
  }
}
