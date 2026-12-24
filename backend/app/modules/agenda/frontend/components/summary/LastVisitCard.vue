<script setup lang="ts">
/**
 * LastVisitCard — smart-card for the patient Resumen grid (issue #182).
 *
 * Registered in ``patient.summary.cards`` by the agenda module, right
 * next to ``NextAppointmentCard``. Shows the patient's most recent
 * completed appointment or performed treatment. A patient with neither
 * gets an explicit "never visited" empty state.
 */
import type { PatientExtended } from '~~/app/types'
import { clinicToday, parseWallClock } from '~~/app/utils/wallClock'
import { clinicDayOffset } from '../../utils/date'
import { intlLocale } from '~~/app/utils/intlLocale'

interface LastVisit {
  source: 'appointment' | 'treatment'
  id: string
  visited_at: string
  professional: { first_name: string, last_name: string } | null
  treatment_type: string | null
}

interface Ctx {
  patient: PatientExtended
}

const props = defineProps<{ ctx: Ctx }>()

const { t, locale } = useI18n()
const api = useApi()
const { currentClinic } = useClinic()

const patientId = computed(() => props.ctx.patient.id)

const { data, status } = await useAsyncData(
  () => `agenda:summary-card:last-visit:${patientId.value}`,
  async () => {
    try {
      return await api.get<{ data: LastVisit | null }>(
        `/api/v1/agenda/patients/${patientId.value}/last-visit`
      )
    } catch {
      return { data: null }
    }
  },
  { watch: [patientId], server: false }
)

const lastVisit = computed<LastVisit | null>(() => data.value?.data ?? null)

const dayLabel = computed(() => {
  if (!lastVisit.value) return ''
  // The visit's clinic day, not the device's (#738).
  const days = -clinicDayOffset(lastVisit.value.visited_at, clinicToday(currentClinic.value?.timezone))
  if (days === 0) return t('appointments.today', 'Hoy')
  if (days === 1) return t('appointments.yesterday', 'Ayer')
  return parseWallClock(lastVisit.value.visited_at)
    .toLocaleDateString(intlLocale(locale.value), { day: 'numeric', month: 'short', year: 'numeric' })
})

const timeLabel = computed(() => {
  if (!lastVisit.value || lastVisit.value.source === 'treatment') return ''
  return parseWallClock(lastVisit.value.visited_at).toLocaleTimeString(intlLocale(locale.value), {
    hour: '2-digit',
    minute: '2-digit'
  })
})

const href = computed(() => {
  if (!lastVisit.value) {
    // Never visited — same target as the next-appointment empty state:
    // the agenda with the patient pre-selected for booking.
    return `/appointments?patient_id=${patientId.value}`
  }
  if (lastVisit.value.source === 'treatment') return `/patients/${patientId.value}?tab=clinical`
  const date = lastVisit.value.visited_at.split('T')[0]
  return `/appointments?highlight=${lastVisit.value.id}&date=${date}`
})

const professionalName = computed(() => {
  const p = lastVisit.value?.professional
  if (!p) return ''
  return [p.first_name, p.last_name].filter(Boolean).join(' ')
})
</script>

<template>
  <SummaryCard
    :title="t('patientDetail.lastVisit', 'Última visita')"
    icon="i-lucide-calendar-check"
    severity="neutral"
    :loading="status === 'pending'"
    :empty="!lastVisit"
    :to="href"
  >
    <template #empty>
      {{ t('patientDetail.neverVisited', 'Sin visitas previas') }}
    </template>

    <div class="space-y-1">
      <div class="flex items-baseline gap-2 flex-wrap">
        <span class="text-h2 text-default">{{ dayLabel }}</span>
        <span class="text-ui text-muted tnum">{{ timeLabel }}</span>
      </div>
      <p
        v-if="professionalName"
        class="text-caption text-muted truncate"
      >
        {{ professionalName }}
      </p>
      <p
        v-if="lastVisit?.treatment_type"
        class="text-caption text-subtle truncate"
      >
        {{ lastVisit.treatment_type }}
      </p>
    </div>

    <template #footer>
      <span>{{ lastVisit?.source === 'treatment' ? t('patientDetail.openTreatments', 'Open treatments') : lastVisit ? t('patientDetail.openAppointment', 'Abrir cita') : t('patientDetail.scheduleAppointment', 'Agendar') }}</span>
    </template>
  </SummaryCard>
</template>
