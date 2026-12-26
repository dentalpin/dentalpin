<script setup lang="ts">
import { intlLocale } from '~~/app/utils/intlLocale'
import { clinicToday } from '~~/app/utils/wallClock'
import { clinicDateTime } from '../utils/acceptTime'

/**
 * Month calendar with the free times of the chosen professional, so reception
 * picks the new day and hour on a calendar instead of typing them.
 */
const props = defineProps<{
  slots: string[] // free start instants (ISO, UTC)
  zone: string // clinic time zone
  date: string // chosen day, YYYY-MM-DD
  time: string // chosen time, HH:mm
  loading?: boolean
}>()
const emit = defineEmits<{
  (e: 'month', firstDay: string): void
  (e: 'pick', value: { date: string, time: string }): void
}>()

const { t, locale } = useI18n()
const pad = (n: number) => String(n).padStart(2, '0')
const month = ref(props.date ? `${props.date.slice(0, 7)}-01` : `${clinicToday(props.zone).slice(0, 7)}-01`)

const byDay = computed(() => {
  const map: Record<string, string[]> = {}
  for (const iso of props.slots) {
    const { date, time } = clinicDateTime(iso, props.zone)
    ;(map[date] ??= []).push(time)
  }
  return map
})

const title = computed(() => {
  const text = new Intl.DateTimeFormat(intlLocale(locale.value), { month: 'long', year: 'numeric', timeZone: 'UTC' })
    .format(new Date(`${month.value}T00:00:00Z`))
  return text.charAt(0).toUpperCase() + text.slice(1)
})
const weekdays = computed(() => {
  const fmt = new Intl.DateTimeFormat(intlLocale(locale.value), { weekday: 'short', timeZone: 'UTC' })
  return Array.from({ length: 7 }, (_, i) => fmt.format(new Date(Date.UTC(2024, 0, 1 + i)))) // Monday first
})
const cells = computed(() => {
  const first = new Date(`${month.value}T00:00:00Z`)
  const offset = (first.getUTCDay() + 6) % 7
  const total = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate()
  const out: ({ day: number, key: string } | null)[] = Array.from({ length: offset }, () => null)
  for (let day = 1; day <= total; day++) out.push({ day, key: `${month.value.slice(0, 7)}-${pad(day)}` })
  return out
})
const times = computed(() => byDay.value[props.date] ?? [])

function shift(delta: number) {
  const base = new Date(`${month.value}T00:00:00Z`)
  const next = new Date(Date.UTC(base.getUTCFullYear(), base.getUTCMonth() + delta, 1))
  month.value = `${next.getUTCFullYear()}-${pad(next.getUTCMonth() + 1)}-01`
}
watch(month, value => emit('month', value), { immediate: true })
watch(() => props.date, (value) => {
  if (value && value.slice(0, 7) !== month.value.slice(0, 7)) month.value = `${value.slice(0, 7)}-01`
})
</script>

<template>
  <div
    class="space-y-3"
    data-testid="accept-calendar"
  >
    <div class="flex items-center justify-between">
      <UButton
        color="neutral"
        variant="ghost"
        icon="i-lucide-chevron-left"
        :aria-label="t('onlineBooking.calendarPrev')"
        @click="shift(-1)"
      />
      <p class="font-medium">
        {{ title }}
      </p>
      <UButton
        color="neutral"
        variant="ghost"
        icon="i-lucide-chevron-right"
        :aria-label="t('onlineBooking.calendarNext')"
        @click="shift(1)"
      />
    </div>
    <div class="grid max-w-md grid-cols-7 gap-1 text-center text-sm">
      <span
        v-for="name in weekdays"
        :key="name"
        class="text-xs uppercase text-muted"
      >{{ name }}</span>
      <template
        v-for="(cell, index) in cells"
        :key="index"
      >
        <span v-if="!cell" />
        <button
          v-else
          type="button"
          class="rounded-md py-1.5"
          :class="[
            cell.key === date ? 'bg-primary text-inverted' : byDay[cell.key] ? 'bg-success/10 font-medium hover:bg-success/20' : 'text-muted opacity-50'
          ]"
          :disabled="!byDay[cell.key]"
          :data-testid="byDay[cell.key] ? 'calendar-day-free' : 'calendar-day'"
          @click="emit('pick', { date: cell.key, time: byDay[cell.key]!.includes(time) ? time : byDay[cell.key]![0]! })"
        >
          {{ cell.day }}
        </button>
      </template>
    </div>
    <p
      v-if="loading"
      class="text-sm text-muted"
    >
      {{ t('onlineBooking.calendarLoading') }}
    </p>
    <div v-else-if="date && times.length">
      <p class="mb-1 text-sm text-muted">
        {{ t('onlineBooking.calendarFreeTimes') }}
      </p>
      <div class="flex flex-wrap gap-1.5">
        <UButton
          v-for="slot in times"
          :key="slot"
          size="xs"
          :color="slot === time ? 'primary' : 'neutral'"
          :variant="slot === time ? 'solid' : 'outline'"
          data-testid="calendar-time"
          @click="emit('pick', { date, time: slot })"
        >
          {{ slot }}
        </UButton>
      </div>
    </div>
    <p
      v-else-if="date"
      class="text-sm text-warning"
    >
      {{ t('onlineBooking.calendarNoFreeTimes') }}
    </p>
  </div>
</template>
