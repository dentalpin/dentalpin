<script setup lang="ts">
import type { Appointment } from '~~/app/types'
import { appointmentClockTime, formatTimeRange } from '../../utils/agendaGrid'

const props = defineProps<{
  appointments: Appointment[]
  topPx: number
  getAccentColor?: (appointment: Appointment) => string
}>()

const emit = defineEmits<{
  select: [appointment: Appointment]
}>()

const { t } = useI18n()
const open = ref(false)

function selectAppointment(appointment: Appointment): void {
  open.value = false
  emit('select', appointment)
}

function patientFullName(appointment: Appointment): string {
  if (!appointment.patient) return t('appointments.noPatient')
  return `${appointment.patient.first_name} ${appointment.patient.last_name}`.trim() || t('appointments.noPatient')
}

function accentColor(appointment: Appointment): string {
  return props.getAccentColor ? props.getAccentColor(appointment) : '#6B7280'
}
</script>

<template>
  <div
    class="absolute end-0.5 z-[16] pointer-events-auto"
    :style="{ top: `${topPx}px` }"
    @click.stop
    @mousedown.stop
  >
    <UPopover v-model:open="open">
      <button
        type="button"
        data-testid="overlap-overflow-pill"
        class="min-w-[30px] h-6 px-1.5 rounded-full bg-[var(--color-primary-soft)] text-[var(--color-primary-soft-text)] ring-1 ring-[var(--color-primary)]/40 hover:ring-[var(--color-primary)] text-[11px] font-semibold tnum shadow-xs cursor-pointer transition-colors"
        :aria-label="t('appointments.overlap.moreCount', { count: appointments.length })"
      >
        +{{ appointments.length }}
      </button>

      <template #content>
        <div
          class="w-64 max-h-72 overflow-y-auto p-2 space-y-1"
          data-testid="overlap-overflow-popover"
        >
          <p class="px-2 py-1 text-caption font-medium text-subtle">
            {{ t('appointments.overlap.hiddenTitle', { count: appointments.length }) }}
          </p>
          <button
            v-for="apt in appointments"
            :key="apt.id"
            type="button"
            data-testid="overlap-overflow-item"
            class="w-full text-start px-2 py-1.5 rounded-md hover:bg-surface-muted transition-colors flex items-start gap-2 cursor-pointer"
            @click="selectAppointment(apt)"
          >
            <span
              class="w-1 self-stretch rounded-full shrink-0 mt-0.5"
              :style="{ backgroundColor: accentColor(apt) }"
            />
            <div class="min-w-0 flex-1">
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-medium text-default truncate">
                  {{ patientFullName(apt) }}
                </span>
                <span class="text-[11px] text-muted tnum shrink-0">
                  {{ formatTimeRange(appointmentClockTime(apt.start_time), appointmentClockTime(apt.end_time)) }}
                </span>
              </div>
              <div
                v-if="apt.cabinet || apt.treatment_type"
                class="text-[11px] text-subtle truncate"
              >
                {{ [apt.cabinet, apt.treatment_type].filter(Boolean).join(' · ') }}
              </div>
            </div>
          </button>
        </div>
      </template>
    </UPopover>
  </div>
</template>
