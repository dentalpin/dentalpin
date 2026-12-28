<script setup lang="ts">
/**
 * Mobile "Find a slot" bottom sheet (#1692).
 *
 * Looks ahead up to 60 days in 14-day batches using the existing
 * appointments and schedules-availability endpoints + the same pure
 * `findNextFreeSlotInRange` engine that drives the day timeline.
 */
import type { Appointment, PaginatedResponse, Professional } from '~~/app/types'
import type { FreeSlotEntry } from '../../composables/useFreeSlots'
import { findNextFreeSlotInRange } from '../../composables/useFreeSlots'
import { useScheduleAvailability } from '../../composables/useScheduleAvailability'
import { clinicNow } from '~~/app/utils/wallClock'
import { formatLocalDate, toWallClockIso } from '../../utils/date'

interface ProfessionalWithColor extends Professional {
  color: string
}

const MAX_LOOKAHEAD_DAYS = 60
const BATCH_DAYS = 14
const DURATION_OPTIONS = [15, 30, 45, 60] as const

const props = defineProps<{
  open: boolean
  professionals: ProfessionalWithColor[]
  defaultProfessionalId: string | null
  timezone?: string | null
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  'found': [payload: { date: Date, slot: FreeSlotEntry, professionalId: string }]
}>()

const { t } = useI18n()
const api = useApi()
const { fetch: fetchAvailability } = useScheduleAvailability()

const selectedDuration = ref<number>(15)
const selectedProfessionalId = ref<string | null>(props.defaultProfessionalId)
const isSearching = ref(false)
const noSlotFound = ref(false)
const searchError = ref(false)
let searchVersion = 0

watch(() => props.open, (isOpen) => {
  if (isOpen) {
    noSlotFound.value = false
    searchError.value = false
    if (
      props.defaultProfessionalId
      && props.professionals.some(p => p.id === props.defaultProfessionalId)
    ) {
      selectedProfessionalId.value = props.defaultProfessionalId
    } else if (
      !selectedProfessionalId.value
      || !props.professionals.some(p => p.id === selectedProfessionalId.value)
    ) {
      selectedProfessionalId.value = props.professionals[0]?.id ?? null
    }
  } else {
    // Invalidate any in-flight search when closing the sheet.
    searchVersion++
    isSearching.value = false
  }
})

function professionalInitials(p: ProfessionalWithColor): string {
  return `${p.first_name?.[0] ?? ''}${p.last_name?.[0] ?? ''}`.toUpperCase()
}

function professionalFullName(p: ProfessionalWithColor): string {
  return `${p.first_name ?? ''} ${p.last_name ?? ''}`.trim()
}

async function fetchAppointmentsBatch(start: Date, end: Date): Promise<Appointment[]> {
  const PAGE_SIZE = 500
  const MAX_PAGES = 10
  const byId = new Map<string, Appointment>()
  for (let page = 1; page <= MAX_PAGES; page++) {
    const params = new URLSearchParams({
      // Clinic wall-clock bounds, read in the clinic's zone (#1899).
      start_date: toWallClockIso(start),
      end_date: toWallClockIso(end),
      page: String(page),
      page_size: String(PAGE_SIZE)
    })
    const response = await api.get<PaginatedResponse<Appointment>>(
      `/api/v1/agenda/appointments?${params.toString()}`,
      { errorToast: false }
    )
    for (const apt of response.data) byId.set(apt.id, apt)
    if (response.data.length < PAGE_SIZE || page * PAGE_SIZE >= response.total) break
  }
  return [...byId.values()]
}

async function runSearch() {
  const profId = selectedProfessionalId.value
  if (!profId || isSearching.value) return

  const version = ++searchVersion
  isSearching.value = true
  noSlotFound.value = false
  searchError.value = false

  try {
    const now = clinicNow(props.timezone)
    const todayStart = new Date(now)
    todayStart.setHours(0, 0, 0, 0)

    for (let offset = 0; offset < MAX_LOOKAHEAD_DAYS; offset += BATCH_DAYS) {
      if (version !== searchVersion) return
      const daysInBatch = Math.min(BATCH_DAYS, MAX_LOOKAHEAD_DAYS - offset)
      const batchStart = new Date(todayStart)
      batchStart.setDate(batchStart.getDate() + offset)
      const batchEnd = new Date(batchStart)
      batchEnd.setDate(batchEnd.getDate() + daysInBatch - 1)
      batchEnd.setHours(23, 59, 59, 999)

      const startIso = formatLocalDate(batchStart)
      const endIso = formatLocalDate(batchEnd)

      const [batchAppointments, batchAvailability] = await Promise.all([
        fetchAppointmentsBatch(batchStart, batchEnd),
        fetchAvailability({ start: startIso, end: endIso, professional_id: profId })
      ])
      if (version !== searchVersion) return

      const match = findNextFreeSlotInRange({
        appointments: batchAppointments,
        availability: batchAvailability,
        resource: { kind: 'professional', id: profId },
        startDate: batchStart,
        days: daysInBatch,
        minDurationMin: selectedDuration.value,
        now
      })

      if (match) {
        emit('found', {
          date: match.date,
          slot: match.slot,
          professionalId: profId
        })
        emit('update:open', false)
        return
      }
    }

    if (version === searchVersion) {
      noSlotFound.value = true
    }
  } catch {
    if (version === searchVersion) {
      searchError.value = true
    }
  } finally {
    if (version === searchVersion) {
      isSearching.value = false
    }
  }
}
</script>

<template>
  <USlideover
    :open="open"
    side="bottom"
    :title="t('appointments.mobile.findSlotTitle')"
    :ui="{ content: 'rounded-t-2xl max-h-[85dvh] bg-surface' }"
    @update:open="emit('update:open', $event)"
  >
    <template #body>
      <div
        data-testid="mobile-find-slot-sheet"
        class="flex flex-col gap-5 pb-4"
      >
        <!-- Duration chips -->
        <div class="flex flex-col gap-2">
          <p class="text-caption font-semibold text-muted uppercase tracking-wide">
            {{ t('appointments.mobile.slotDuration') }}
          </p>
          <div class="grid grid-cols-4 gap-2">
            <button
              v-for="dur in DURATION_OPTIONS"
              :key="dur"
              type="button"
              :data-testid="`slot-search-duration-${dur}`"
              :aria-pressed="selectedDuration === dur"
              class="min-h-11 px-2 py-2 rounded-token-md text-ui tnum font-medium transition-colors border"
              :class="selectedDuration === dur
                ? 'bg-[var(--color-primary-soft)] text-[var(--color-primary-soft-text)] border-[var(--color-primary-soft-text)]'
                : 'bg-surface text-default border-default hover:bg-surface-muted'"
              @click="selectedDuration = dur; noSlotFound = false"
            >
              {{ dur }} min
            </button>
          </div>
        </div>

        <!-- Professional selection -->
        <div class="flex flex-col gap-2">
          <p class="text-caption font-semibold text-muted uppercase tracking-wide">
            {{ t('appointments.professional') }}
          </p>
          <div
            v-if="professionals.length > 0"
            class="flex flex-col gap-1.5 max-h-52 overflow-y-auto"
          >
            <button
              v-for="prof in professionals"
              :key="prof.id"
              type="button"
              :data-testid="`slot-search-prof-${prof.id}`"
              :aria-pressed="selectedProfessionalId === prof.id"
              class="w-full min-h-11 flex items-center justify-between gap-3 px-3 py-2 rounded-token-md text-start transition-colors border"
              :class="selectedProfessionalId === prof.id
                ? 'bg-[var(--color-primary-soft)] text-[var(--color-primary-soft-text)] border-[var(--color-primary-soft-text)] font-medium'
                : 'bg-surface text-default border-subtle hover:bg-surface-muted'"
              @click="selectedProfessionalId = prof.id; noSlotFound = false"
            >
              <span class="flex items-center gap-2.5 min-w-0">
                <span
                  class="inline-flex items-center justify-center w-6 h-6 rounded-full text-caption text-white font-semibold shrink-0"
                  :style="{ backgroundColor: prof.color }"
                >
                  {{ professionalInitials(prof) }}
                </span>
                <span class="text-ui truncate">{{ professionalFullName(prof) }}</span>
              </span>
              <UIcon
                v-if="selectedProfessionalId === prof.id"
                name="i-lucide-check"
                class="w-4 h-4 shrink-0"
              />
            </button>
          </div>
          <p
            v-else
            class="text-caption text-muted"
          >
            {{ t('appointments.noProfessionals') }}
          </p>
        </div>

        <!-- No slot / error feedback -->
        <UAlert
          v-if="noSlotFound"
          data-testid="slot-search-empty"
          color="warning"
          variant="subtle"
          icon="i-lucide-calendar-x"
          :title="t('appointments.mobile.noSlotIn60Days')"
        />
        <UAlert
          v-else-if="searchError"
          data-testid="slot-search-error"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :title="t('common.serverError')"
        />

        <!-- Submit -->
        <UButton
          data-testid="slot-search-submit"
          color="primary"
          size="lg"
          block
          icon="i-lucide-search"
          class="min-h-12"
          :loading="isSearching"
          :disabled="!selectedProfessionalId || isSearching"
          @click="runSearch"
        >
          {{ isSearching ? t('appointments.mobile.searchingSlots') : t('appointments.mobile.searchSlot') }}
        </UButton>
      </div>
    </template>
  </USlideover>
</template>
