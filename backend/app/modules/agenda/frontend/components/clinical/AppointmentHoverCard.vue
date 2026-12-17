<script setup lang="ts">
import type { Appointment, ClinicalNote } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'
import { useAppointmentStatus } from '../../composables/useAppointmentStatus'
import { useAppointmentHoverNotes } from '../../composables/useAppointmentHoverNotes'
import type { AnchorRect } from '../../composables/useAppointmentHoverCard'
import { appointmentClockTime, formatTimeRange } from '../../utils/agendaGrid'
import { appointmentDurationMinutes } from '../../utils/appointmentTiming'

const MAX_PREVIEW_NOTES = 2
const MAX_NOTE_CHARS = 140

interface ProfessionalBriefWithColor {
  id: string
  first_name: string
  last_name: string
  color: string
}

const props = defineProps<{
  open: boolean
  appointment: Appointment | null
  anchorRect: AnchorRect | null
  professional?: ProfessionalBriefWithColor | null
  cabinetColor?: string | null
}>()

const { t, locale } = useI18n()
const { can } = usePermissions()
const { statusColour, statusIcon, statusLabel } = useAppointmentStatus()
const notesIndicator = useAppointmentNotesIndicator()
const hoverNotes = useAppointmentHoverNotes()

const canReadPatient = computed(() => can(PERMISSIONS.patients.read))
const canReadCabinets = computed(() => can(PERMISSIONS.cabinets.read))
const canReadNotes = computed(() => can(PERMISSIONS.clinicalNotes.read))

const popoverOpen = computed(() => props.open && Boolean(props.appointment))

const anchorStyle = computed<Record<string, string>>(() => {
  const rect = props.anchorRect
  if (!rect) {
    return { top: '0px', left: '0px', width: '0px', height: '0px' }
  }
  return {
    top: `${rect.top}px`,
    left: `${rect.left}px`,
    width: `${rect.width}px`,
    height: `${rect.height}px`
  }
})

const patientName = computed(() => {
  const p = props.appointment?.patient
  if (!p) return t('appointments.noPatient')
  return `${p.first_name} ${p.last_name}`.trim() || t('appointments.noPatient')
})

const patientPhone = computed<string | null>(() => {
  if (!canReadPatient.value) return null
  const p = props.appointment?.patient as (Appointment['patient'] & { mobile?: string | null }) | undefined
  const raw = p?.mobile || p?.phone || null
  return raw ? raw.trim() || null : null
})

const timeRangeText = computed(() => {
  if (!props.appointment) return ''
  return formatTimeRange(
    appointmentClockTime(props.appointment.start_time),
    appointmentClockTime(props.appointment.end_time)
  )
})

const durationMinutes = computed(() => {
  if (!props.appointment) return 0
  return Math.max(0, appointmentDurationMinutes(props.appointment))
})

const professionalDisplay = computed(() => {
  if (props.professional) {
    return {
      name: `${props.professional.first_name} ${props.professional.last_name}`.trim(),
      color: props.professional.color
    }
  }
  const embedded = props.appointment?.professional
  if (embedded) {
    return {
      name: `${embedded.first_name} ${embedded.last_name}`.trim(),
      color: '#6B7280'
    }
  }
  return null
})

const cabinetDisplay = computed(() => {
  if (!canReadCabinets.value) return null
  return props.appointment?.cabinet || null
})

const treatmentsSummary = computed<string[]>(() => {
  const apt = props.appointment
  if (!apt) return []
  const names: string[] = []
  const lang = locale.value
  const shortLang = lang.split('-')[0] ?? lang

  if (apt.treatments && apt.treatments.length > 0) {
    for (const tr of apt.treatments) {
      const label = tr.names?.[lang]
        || tr.names?.[shortLang]
        || tr.names?.es
        || tr.names?.en
        || Object.values(tr.names ?? {})[0]
        || tr.internal_code
      if (label) {
        names.push(tr.tooth_number ? `${label} (#${tr.tooth_number})` : label)
      }
    }
  }

  if (apt.treatment_type && !names.includes(apt.treatment_type)) {
    names.push(apt.treatment_type)
  }

  return names
})

const appointmentHasNotes = computed(() => {
  if (!props.appointment) return false
  return canReadNotes.value && notesIndicator.has(props.appointment.id)
})

const cachedNotes = computed<ClinicalNote[]>(() => {
  if (!props.appointment || !appointmentHasNotes.value) return []
  return hoverNotes.getCached(props.appointment.id) ?? []
})

const loadingNotes = computed(() => {
  if (!props.appointment || !appointmentHasNotes.value) return false
  return hoverNotes.isLoading(props.appointment.id)
})

const previewNotes = computed<string[]>(() => {
  return cachedNotes.value.slice(0, MAX_PREVIEW_NOTES).map((note) => {
    const collapsed = note.body.replace(/\s+/g, ' ').trim()
    if (collapsed.length <= MAX_NOTE_CHARS) return collapsed
    return `${collapsed.slice(0, MAX_NOTE_CHARS - 1).trimEnd()}…`
  })
})

const extraNotesCount = computed(() => Math.max(0, cachedNotes.value.length - MAX_PREVIEW_NOTES))

watch(
  // The indicator revision is watched too: if notes are refetched while
  // the card is open, the stale cached text is dropped and reloaded.
  () => [popoverOpen.value, props.appointment?.id, notesIndicator.revision?.value] as const,
  ([isOpen, aptId]) => {
    if (!isOpen || !aptId) return
    void hoverNotes.fetchIfNeeded(aptId, notesIndicator.has(aptId))
  },
  { immediate: true }
)
</script>

<template>
  <UPopover
    :open="popoverOpen"
    :modal="false"
    :dismissible="false"
    :content="{ side: 'right', align: 'start', sideOffset: 8, collisionPadding: 12 }"
    :ui="{ content: 'pointer-events-none z-50 w-72 p-3 shadow-lg' }"
  >
    <template #anchor>
      <span
        aria-hidden="true"
        class="fixed pointer-events-none"
        :style="anchorStyle"
      />
    </template>

    <template #content>
      <div
        v-if="appointment"
        data-testid="appointment-hover-card"
        class="space-y-2 text-xs text-default"
      >
        <!-- Header: patient name + status -->
        <div class="flex items-start justify-between gap-2">
          <div
            data-testid="hover-card-patient"
            class="text-sm font-semibold text-default leading-snug break-words min-w-0"
          >
            {{ patientName }}
          </div>
          <span
            data-testid="hover-card-status"
            class="inline-flex items-center gap-1 shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium bg-surface-muted text-default ring-1 ring-[var(--color-border)]"
          >
            <span
              class="w-2 h-2 rounded-full shrink-0"
              :style="{ backgroundColor: statusColour(appointment.status) }"
            />
            <UIcon
              :name="statusIcon(appointment.status)"
              class="w-3 h-3 shrink-0"
            />
            <span>{{ statusLabel(appointment.status) }}</span>
          </span>
        </div>

        <!-- Time & duration -->
        <div
          data-testid="hover-card-time"
          class="flex items-center gap-1.5 text-muted tnum"
        >
          <UIcon
            name="i-lucide-clock"
            class="w-3.5 h-3.5 shrink-0 text-subtle"
          />
          <span class="font-medium text-default">{{ timeRangeText }}</span>
          <span>·</span>
          <span>{{ t('appointments.hoverCard.durationMinutes', { minutes: durationMinutes }) }}</span>
        </div>

        <!-- Details list -->
        <div class="space-y-1.5 pt-1 border-t border-[var(--color-border-subtle)]">
          <!-- Professional -->
          <div
            v-if="professionalDisplay"
            data-testid="hover-card-professional"
            class="flex items-center gap-1.5 min-w-0"
          >
            <span
              class="w-2.5 h-2.5 rounded-full shrink-0"
              :style="{ backgroundColor: professionalDisplay.color }"
            />
            <span class="truncate">{{ professionalDisplay.name }}</span>
          </div>

          <!-- Cabinet -->
          <div
            v-if="cabinetDisplay"
            data-testid="hover-card-cabinet"
            class="flex items-center gap-1.5 min-w-0"
          >
            <UIcon
              name="i-lucide-door-open"
              class="w-3.5 h-3.5 shrink-0 text-subtle"
            />
            <span
              v-if="cabinetColor"
              class="w-2 h-2 rounded-full shrink-0"
              :style="{ backgroundColor: cabinetColor }"
            />
            <span class="truncate">{{ cabinetDisplay }}</span>
          </div>

          <!-- Patient phone -->
          <div
            v-if="patientPhone"
            data-testid="hover-card-phone"
            class="flex items-center gap-1.5 min-w-0 tnum"
          >
            <UIcon
              name="i-lucide-phone"
              class="w-3.5 h-3.5 shrink-0 text-subtle"
            />
            <span class="truncate">{{ patientPhone }}</span>
          </div>

          <!-- Treatments / reason -->
          <div
            v-if="treatmentsSummary.length > 0"
            data-testid="hover-card-treatments"
            class="flex items-start gap-1.5 min-w-0"
          >
            <UIcon
              name="i-lucide-stethoscope"
              class="w-3.5 h-3.5 shrink-0 text-subtle mt-0.5"
            />
            <span class="line-clamp-2 text-muted">
              {{ treatmentsSummary.join(', ') }}
            </span>
          </div>
        </div>

        <!-- Appointment notes (lazy-loaded, permission + indicator gated) -->
        <div
          v-if="appointmentHasNotes"
          data-testid="hover-card-notes"
          class="pt-1.5 border-t border-[var(--color-border-subtle)] space-y-1"
        >
          <div class="flex items-center gap-1 text-[11px] font-medium text-subtle">
            <UIcon
              name="i-lucide-sticky-note"
              class="w-3 h-3 shrink-0 text-primary"
            />
            <span>{{ t('appointments.notes') }}</span>
          </div>
          <p
            v-if="loadingNotes"
            class="text-[11px] text-subtle italic"
          >
            {{ t('appointments.hoverCard.loadingNotes') }}
          </p>
          <template v-else-if="previewNotes.length > 0">
            <p
              v-for="(line, idx) in previewNotes"
              :key="idx"
              class="text-xs text-muted line-clamp-2 break-words"
            >
              {{ line }}
            </p>
            <p
              v-if="extraNotesCount > 0"
              class="text-[11px] text-subtle"
            >
              {{ t('appointments.hoverCard.moreNotes', { count: extraNotesCount }) }}
            </p>
          </template>
        </div>
      </div>
    </template>
  </UPopover>
</template>
