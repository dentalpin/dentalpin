<script setup lang="ts">
/**
 * Mobile appointment quick-actions bottom sheet (#1692).
 *
 * Opens on appointment card tap with phone/WhatsApp links (only when a
 * phone is present, and without prefilled health data), status changes
 * via the canonical transition API, move/open modal triggers, and the
 * cancel flow with confirmation — gated by `PERMISSIONS.appointments.write`.
 */
import type { Appointment } from '~~/app/types'
import type { TransitionDescriptor } from '../../composables/useAppointmentStatus'
import { useAppointmentStatus } from '../../composables/useAppointmentStatus'
import { PERMISSIONS } from '~~/app/config/permissions'
import { parseWallClock } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'
import { formatDuration } from '../../composables/useFreeSlots'
import {
  buildTelHref,
  buildWhatsAppHref,
  formatAppointmentTreatment
} from '../../utils/mobileAgenda'

const props = defineProps<{
  open: boolean
  appointment: Appointment | null
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  'open-appointment': [appointment: Appointment]
  'move-appointment': [appointment: Appointment]
  'updated': []
}>()

const { t, locale } = useI18n()
const toast = useToast()
const { can } = usePermissions()
const { transition } = useAppointments()
const { nextTransitions, canTransition, statusColour, statusIcon, statusLabel } = useAppointmentStatus()
const completionFollowup = useCompletionFollowup()

const isBusy = ref(false)
const confirmingCancel = ref(false)
const cancelNote = ref('')

watch(() => props.open, (isOpen) => {
  if (!isOpen) {
    confirmingCancel.value = false
    cancelNote.value = ''
  }
})

watch(() => props.appointment?.id, () => {
  confirmingCancel.value = false
  cancelNote.value = ''
})

const canWrite = computed(() => can(PERMISSIONS.appointments.write))

const patientName = computed(() => {
  const p = props.appointment?.patient
  if (!p) return t('appointments.noPatient')
  const full = `${p.first_name ?? ''} ${p.last_name ?? ''}`.trim()
  return full || t('appointments.noPatient')
})

const treatmentLabel = computed(() => {
  if (!props.appointment) return ''
  return formatAppointmentTreatment(props.appointment, locale.value)
})

const timeRangeLabel = computed(() => {
  if (!props.appointment) return ''
  const s = parseWallClock(props.appointment.start_time)
  const e = parseWallClock(props.appointment.end_time)
  const fmt = (d: Date) => d.toLocaleTimeString(intlLocale(locale.value), {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false
  })
  const dur = Math.max(0, Math.round((e.getTime() - s.getTime()) / 60000))
  return `${fmt(s)}–${fmt(e)} · ${formatDuration(dur)}`
})

const telHref = computed(() => buildTelHref(props.appointment?.patient?.phone))
const whatsappHref = computed(() => buildWhatsAppHref(props.appointment?.patient?.phone))

const nonDestructiveTransitions = computed<readonly TransitionDescriptor[]>(() => {
  if (!props.appointment || !canWrite.value) return []
  return nextTransitions(props.appointment.status).filter(tr => !tr.destructive)
})

const canCancel = computed(() => {
  if (!props.appointment || !canWrite.value) return false
  return canTransition(props.appointment.status, 'cancelled')
})

async function runStatusTransition(tr: TransitionDescriptor) {
  const apt = props.appointment
  if (!apt || isBusy.value) return
  isBusy.value = true
  try {
    await transition(apt.id, tr.to)
    emit('updated')
    emit('update:open', false)
    if (tr.to === 'completed') {
      completionFollowup.trigger(apt)
    }
  } catch {
    toast.add({ title: t('appointments.transitionFailed'), color: 'error' })
  } finally {
    isBusy.value = false
  }
}

async function confirmCancel() {
  const apt = props.appointment
  if (!apt || isBusy.value) return
  isBusy.value = true
  try {
    await transition(apt.id, 'cancelled', cancelNote.value.trim() || undefined)
    emit('updated')
    emit('update:open', false)
  } catch {
    toast.add({ title: t('appointments.transitionFailed'), color: 'error' })
  } finally {
    isBusy.value = false
  }
}

function handleMove() {
  if (!props.appointment) return
  const apt = props.appointment
  emit('update:open', false)
  emit('move-appointment', apt)
}

function handleOpen() {
  if (!props.appointment) return
  const apt = props.appointment
  emit('update:open', false)
  emit('open-appointment', apt)
}
</script>

<template>
  <USlideover
    :open="open && !!appointment"
    side="bottom"
    :title="patientName"
    :description="timeRangeLabel"
    :ui="{ content: 'rounded-t-2xl max-h-[85dvh] bg-surface' }"
    @update:open="emit('update:open', $event)"
  >
    <template #body>
      <div
        v-if="appointment"
        data-testid="mobile-quick-actions-sheet"
        class="flex flex-col gap-3 pb-4"
      >
        <!-- Summary pill row -->
        <div class="flex items-center justify-between gap-2 pb-2 border-b border-subtle">
          <p
            v-if="treatmentLabel"
            class="text-caption text-muted truncate flex-1 min-w-0"
          >
            {{ treatmentLabel }}
          </p>
          <span
            class="inline-flex items-center gap-1 text-caption font-medium shrink-0"
            :style="{ color: statusColour(appointment.status) }"
          >
            <UIcon
              :name="statusIcon(appointment.status)"
              class="w-3.5 h-3.5"
            />
            {{ statusLabel(appointment.status) }}
          </span>
        </div>

        <!-- Cancel confirmation step -->
        <div
          v-if="confirmingCancel"
          data-testid="qa-cancel-confirm"
          class="flex flex-col gap-3"
        >
          <p class="text-ui text-default">
            {{ t('appointments.confirmCancelMessage') }}
          </p>
          <UFormField :label="t('appointments.noteLabel')">
            <UTextarea
              v-model="cancelNote"
              :rows="2"
              :maxlength="500"
            />
          </UFormField>
          <div class="flex items-center gap-2 pt-1">
            <UButton
              variant="outline"
              color="neutral"
              class="flex-1 min-h-11 justify-center"
              :disabled="isBusy"
              @click="confirmingCancel = false"
            >
              {{ t('common.back') }}
            </UButton>
            <UButton
              data-testid="qa-cancel-confirm-btn"
              color="error"
              class="flex-1 min-h-11 justify-center"
              :loading="isBusy"
              @click="confirmCancel"
            >
              {{ t('appointments.transitions.cancelled') }}
            </UButton>
          </div>
        </div>

        <!-- Main actions -->
        <div
          v-else
          class="flex flex-col gap-2"
        >
          <!-- Phone actions (only when payload carries a valid phone) -->
          <div
            v-if="telHref || whatsappHref"
            class="grid grid-cols-2 gap-2"
          >
            <a
              v-if="telHref"
              data-testid="qa-call"
              :href="telHref"
              class="min-h-11 inline-flex items-center justify-center gap-2 px-3 py-2 rounded-token-md border border-default bg-surface text-ui font-medium text-default hover:bg-surface-muted transition-colors"
            >
              <UIcon
                name="i-lucide-phone"
                class="w-4 h-4 text-[var(--color-primary-soft-text)]"
              />
              <span>{{ t('appointments.mobile.call') }}</span>
            </a>
            <a
              v-if="whatsappHref"
              data-testid="qa-whatsapp"
              :href="whatsappHref"
              target="_blank"
              rel="noopener noreferrer"
              class="min-h-11 inline-flex items-center justify-center gap-2 px-3 py-2 rounded-token-md border border-default bg-surface text-ui font-medium text-default hover:bg-surface-muted transition-colors"
            >
              <UIcon
                name="i-lucide-message-circle"
                class="w-4 h-4 text-[var(--color-success-text)]"
              />
              <span>{{ t('appointments.mobile.whatsapp') }}</span>
            </a>
          </div>

          <!-- Status transitions (e.g. Ha llegado / Confirmar / En sala / Completar) -->
          <UButton
            v-for="tr in nonDestructiveTransitions"
            :key="tr.to"
            :data-testid="`qa-status-${tr.to}`"
            :icon="tr.icon"
            color="primary"
            variant="soft"
            size="lg"
            block
            class="min-h-11 justify-start"
            :loading="isBusy"
            :disabled="isBusy"
            @click="runStatusTransition(tr)"
          >
            {{ t(tr.labelKey) }}
          </UButton>

          <!-- Move (opens edit modal) -->
          <UButton
            v-if="canWrite"
            data-testid="qa-move"
            icon="i-lucide-calendar-clock"
            color="neutral"
            variant="outline"
            size="lg"
            block
            class="min-h-11 justify-start"
            :disabled="isBusy"
            @click="handleMove"
          >
            {{ t('appointments.mobile.move') }}
          </UButton>

          <!-- Open (current detail/edit modal) -->
          <UButton
            data-testid="qa-open"
            icon="i-lucide-external-link"
            color="neutral"
            variant="ghost"
            size="lg"
            block
            class="min-h-11 justify-start"
            :disabled="isBusy"
            @click="handleOpen"
          >
            {{ t('appointments.mobile.open') }}
          </UButton>

          <!-- Cancel (destructive, triggers confirmation step) -->
          <UButton
            v-if="canCancel"
            data-testid="qa-cancel"
            icon="i-lucide-x-circle"
            color="error"
            variant="soft"
            size="lg"
            block
            class="min-h-11 justify-start"
            :disabled="isBusy"
            @click="confirmingCancel = true"
          >
            {{ t('appointments.transitions.cancelled') }}
          </UButton>
        </div>
      </div>
    </template>
  </USlideover>
</template>
