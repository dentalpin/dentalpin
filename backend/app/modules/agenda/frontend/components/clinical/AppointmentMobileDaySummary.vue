<script setup lang="ts">
/**
 * Sticky mobile-agenda summary bar (#61 / #1692).
 *
 * Composes:
 *   1. Compact single-button resource picker (`👤 Elena M. ▾` / `🚪 Gabinete 1 ▾`)
 *      opening a bottom sheet with Professionals and Cabinets sections, paired
 *      with the "Find a slot" button.
 *   2. Optional weekly-availability chips.
 *   3. Day metrics — total free time, next free slot, qualifying-gaps count.
 *   4. Min-duration filter chips.
 */
import type { Professional, Cabinet } from '~~/app/types'
import type { AvailabilityChip } from '../../composables/useWeekAvailability'
import type { VisitBadge } from '../../composables/useProfessionalVisits'
import type { ResourceKind, DaySummary } from '../../composables/useFreeSlots'
import { formatDuration } from '../../composables/useFreeSlots'
import { formatCompactProfessionalLabel } from '../../utils/mobileAgenda'
import { intlLocale } from '~~/app/utils/intlLocale'

interface ProfessionalWithColor extends Professional {
  color: string
}

const props = defineProps<{
  resourceKind: ResourceKind
  resourceId: string | null
  professionals: ProfessionalWithColor[]
  cabinets: Cabinet[]
  availabilityChips?: AvailabilityChip[]
  visitBadges?: VisitBadge[]
  summary: DaySummary
  minDurationMin: number
  isLoading?: boolean
}>()

const emit = defineEmits<{
  'update:resourceKind': [value: ResourceKind]
  'update:resourceId': [value: string]
  'update:minDurationMin': [value: number]
  'select-resource': [payload: { kind: ResourceKind, id: string }]
  'open-find-slot': []
}>()

const { t, locale } = useI18n()

const MIN_DURATION_OPTIONS = [15, 20, 30, 45, 60]
const isResourceSheetOpen = ref(false)

const selectedProfessional = computed(() =>
  props.resourceKind === 'professional'
    ? props.professionals.find(p => p.id === props.resourceId) ?? null
    : null
)

const selectedCabinet = computed(() =>
  props.resourceKind === 'cabinet'
    ? props.cabinets.find(c => c.name === props.resourceId) ?? null
    : null
)

const pickerIcon = computed(() =>
  props.resourceKind === 'cabinet' ? 'i-lucide-door-open' : 'i-lucide-user-round'
)

const pickerLabel = computed(() => {
  if (props.resourceKind === 'professional') {
    if (selectedProfessional.value) {
      return formatCompactProfessionalLabel(selectedProfessional.value)
    }
    return t('appointments.freeSlots.byProfessional', 'Profesional')
  }
  if (selectedCabinet.value) return selectedCabinet.value.name
  return t('appointments.freeSlots.byCabinet', 'Gabinete')
})

function pickResource(kind: ResourceKind, id: string) {
  emit('select-resource', { kind, id })
  if (kind !== props.resourceKind) emit('update:resourceKind', kind)
  if (id !== props.resourceId) emit('update:resourceId', id)
  isResourceSheetOpen.value = false
}

function selectMinDuration(value: number) {
  if (value !== props.minDurationMin) emit('update:minDurationMin', value)
}

function professionalInitials(p: ProfessionalWithColor): string {
  return `${p.first_name?.[0] ?? ''}${p.last_name?.[0] ?? ''}`.toUpperCase()
}

function professionalLabel(p: ProfessionalWithColor): string {
  return `${p.first_name ?? ''} ${p.last_name ?? ''}`.trim()
}

function formatNextFreeTime(d: Date): string {
  return d.toLocaleTimeString(intlLocale(locale.value), { hour: '2-digit', minute: '2-digit', hour12: false })
}

function minDurationLabel(value: number): string {
  return value >= 60 ? `${value}+` : `${value}`
}
</script>

<template>
  <div class="bg-surface border-b border-subtle">
    <!-- Compact resource picker button + Find a slot button -->
    <div class="flex items-center gap-2 px-3 pt-2 pb-1.5">
      <button
        type="button"
        data-testid="mobile-resource-picker-btn"
        class="flex-1 min-w-0 min-h-11 inline-flex items-center justify-between gap-2 px-3 py-2 rounded-token-md bg-surface-muted text-default text-ui font-medium ring-1 ring-[var(--color-border)] hover:bg-surface-sunken transition-colors"
        :aria-label="t('appointments.mobile.selectResource')"
        @click="isResourceSheetOpen = true"
      >
        <span class="inline-flex items-center gap-2 min-w-0">
          <UIcon
            :name="pickerIcon"
            class="w-4 h-4 shrink-0 text-[var(--color-primary-soft-text)]"
          />
          <span class="truncate">{{ pickerLabel }}</span>
        </span>
        <UIcon
          name="i-lucide-chevron-down"
          class="w-4 h-4 shrink-0 text-muted"
        />
      </button>

      <UButton
        data-testid="mobile-find-slot-btn"
        color="primary"
        variant="soft"
        size="sm"
        icon="i-lucide-calendar-search"
        class="min-h-11 px-3 shrink-0"
        @click="emit('open-find-slot')"
      >
        {{ t('appointments.mobile.findSlot') }}
      </UButton>
    </div>

    <!-- Specialist visit-day pills (informative, high-visibility) -->
    <div
      v-if="visitBadges?.length"
      data-testid="mobile-visit-badges"
      class="flex flex-wrap gap-1.5 px-3 pb-1.5"
    >
      <span
        v-for="visit in visitBadges"
        :key="visit.id"
        data-testid="mobile-visit-badge"
        class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-caption font-semibold shadow-xs max-w-full"
        :style="{ backgroundColor: visit.color, color: visit.textColor }"
        :title="visit.note || undefined"
      >
        <UIcon
          name="i-lucide-calendar-check-2"
          class="w-3 h-3 shrink-0"
        />
        <span class="truncate">{{ visit.name }}</span>
        <span
          v-if="visit.times"
          class="opacity-90 font-normal shrink-0 tnum"
        >
          {{ visit.times }}
        </span>
      </span>
    </div>

    <!-- Availability chips (optional schedules module) -->
    <div
      v-if="availabilityChips?.length"
      class="flex flex-wrap gap-1 px-3 pb-1.5"
    >
      <span
        v-for="chip in availabilityChips"
        :key="chip.id"
        class="text-caption rounded px-1 border-s-2"
        :style="{ borderColor: chip.color }"
      >
        {{ chip.name }} {{ chip.times }}
      </span>
    </div>

    <!-- Day metrics row -->
    <div class="flex items-center gap-2 px-3 py-1.5 overflow-x-auto no-scrollbar text-caption">
      <div
        class="shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-token-sm bg-[var(--color-primary-soft)]/50 text-[var(--color-primary-soft-text)]"
      >
        <UIcon
          name="i-lucide-clock"
          class="w-3.5 h-3.5"
        />
        <span class="tnum">
          {{ summary.totalFreeMin > 0
            ? formatDuration(summary.totalFreeMin)
            : t('appointments.freeSlots.noFreeTime', 'Sin huecos') }}
          <span class="text-[var(--color-primary-soft-text)]">
            {{ t('appointments.freeSlots.freeShort', 'libres') }}
          </span>
        </span>
      </div>
      <div
        v-if="summary.nextFreeStart && summary.nextFreeDurationMin"
        class="shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-token-sm bg-surface-muted text-default"
      >
        <UIcon
          name="i-lucide-arrow-right-circle"
          class="w-3.5 h-3.5"
        />
        <span class="tnum">
          {{ t('appointments.freeSlots.nextFreeAt', {
            time: formatNextFreeTime(summary.nextFreeStart)
          }) }}
          <span class="text-muted">
            ({{ formatDuration(summary.nextFreeDurationMin) }})
          </span>
        </span>
      </div>
      <div
        class="shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-token-sm bg-surface-muted text-muted"
      >
        <UIcon
          name="i-lucide-list"
          class="w-3.5 h-3.5"
        />
        <span class="tnum">
          {{ t('appointments.freeSlots.gapsAtLeast', {
            count: summary.qualifyingGapsCount,
            min: minDurationMin
          }) }}
        </span>
      </div>
    </div>

    <!-- Min-duration chips -->
    <div class="flex items-center gap-1.5 px-3 pb-2 overflow-x-auto no-scrollbar">
      <span class="text-caption text-muted shrink-0 me-1">
        {{ t('appointments.freeSlots.minDuration', 'Mínimo') }}
      </span>
      <button
        v-for="opt in MIN_DURATION_OPTIONS"
        :key="opt"
        type="button"
        class="shrink-0 px-3 py-1.5 rounded-token-sm text-ui transition-colors min-h-11 min-w-11 tnum"
        :class="minDurationMin === opt
          ? 'bg-[var(--color-primary-soft)] text-[var(--color-primary-soft-text)] font-medium ring-1 ring-[var(--color-primary-soft-text)]'
          : 'text-muted hover:bg-surface-muted'"
        @click="selectMinDuration(opt)"
      >
        {{ minDurationLabel(opt) }}
      </button>
    </div>

    <!-- Resource picker bottom sheet (Professionals + Cabinets) -->
    <USlideover
      v-model:open="isResourceSheetOpen"
      side="bottom"
      :title="t('appointments.mobile.selectResource')"
      :ui="{ content: 'rounded-t-2xl max-h-[80dvh] bg-surface' }"
    >
      <template #body>
        <div
          data-testid="mobile-resource-sheet"
          class="flex flex-col gap-5 pb-4"
        >
          <!-- Section 1: Professionals -->
          <div class="flex flex-col gap-1.5">
            <p class="text-caption font-semibold text-muted uppercase tracking-wide px-1">
              {{ t('appointments.mobile.professionalsSection') }}
            </p>
            <button
              v-for="prof in professionals"
              :key="prof.id"
              type="button"
              :data-testid="`resource-option-prof-${prof.id}`"
              :aria-pressed="resourceKind === 'professional' && resourceId === prof.id"
              class="w-full min-h-11 flex items-center justify-between gap-3 px-3 py-2 rounded-token-md text-start transition-colors"
              :class="resourceKind === 'professional' && resourceId === prof.id
                ? 'bg-[var(--color-primary-soft)] text-[var(--color-primary-soft-text)] font-medium'
                : 'text-default hover:bg-surface-muted'"
              @click="pickResource('professional', prof.id)"
            >
              <span class="flex items-center gap-2.5 min-w-0">
                <span
                  class="inline-flex items-center justify-center w-6 h-6 rounded-full text-caption text-white font-semibold shrink-0"
                  :style="{ backgroundColor: prof.color }"
                >
                  {{ professionalInitials(prof) }}
                </span>
                <span class="text-ui truncate">{{ professionalLabel(prof) }}</span>
              </span>
              <UIcon
                v-if="resourceKind === 'professional' && resourceId === prof.id"
                name="i-lucide-check"
                class="w-4 h-4 shrink-0"
              />
            </button>
            <p
              v-if="professionals.length === 0"
              class="text-caption text-muted px-3 py-2"
            >
              {{ t('appointments.noProfessionals') }}
            </p>
          </div>

          <!-- Section 2: Cabinets -->
          <div class="flex flex-col gap-1.5">
            <p class="text-caption font-semibold text-muted uppercase tracking-wide px-1">
              {{ t('appointments.mobile.cabinetsSection') }}
            </p>
            <button
              v-for="cab in cabinets"
              :key="cab.id"
              type="button"
              :data-testid="`resource-option-cab-${cab.name}`"
              :aria-pressed="resourceKind === 'cabinet' && resourceId === cab.name"
              class="w-full min-h-11 flex items-center justify-between gap-3 px-3 py-2 rounded-token-md text-start transition-colors"
              :class="resourceKind === 'cabinet' && resourceId === cab.name
                ? 'bg-[var(--color-primary-soft)] text-[var(--color-primary-soft-text)] font-medium'
                : 'text-default hover:bg-surface-muted'"
              @click="pickResource('cabinet', cab.name)"
            >
              <span class="flex items-center gap-2.5 min-w-0">
                <span
                  class="inline-block w-3 h-3 rounded-full shrink-0"
                  :style="{ backgroundColor: cab.color }"
                />
                <span class="text-ui truncate">{{ cab.name }}</span>
              </span>
              <UIcon
                v-if="resourceKind === 'cabinet' && resourceId === cab.name"
                name="i-lucide-check"
                class="w-4 h-4 shrink-0"
              />
            </button>
            <p
              v-if="cabinets.length === 0"
              class="text-caption text-muted px-3 py-2"
            >
              {{ t('appointments.cabinetAssignment.unassigned') }}
            </p>
          </div>
        </div>
      </template>
    </USlideover>
  </div>
</template>

<style scoped>
.no-scrollbar::-webkit-scrollbar { display: none; }
.no-scrollbar { -ms-overflow-style: none; scrollbar-width: none; }
</style>
