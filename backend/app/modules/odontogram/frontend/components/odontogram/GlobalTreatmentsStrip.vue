<script setup lang="ts">
/**
 * GlobalTreatmentsStrip - shows global_mouth / global_arch treatments as chips
 * under the odontogram chart. Plan items like cleaning, whitening or full-arch
 * splints don't target specific teeth, so they live here rather than on the
 * chart itself.
 *
 * Hover on a chip emits the treatment id, so the parent can highlight the
 * corresponding row in the plan list. Hover on `global_arch` chips also emits
 * the arch so the chart can paint an arch halo.
 *
 * Clicking a chip opens a popover with treatment details (name, status, date,
 * performer) and a delete action when the user has write permission and the
 * chart is not read-only.
 */
import type { Treatment } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'
import { intlLocale } from '~~/app/utils/intlLocale'
import { parseDateOnly } from '~~/app/utils/wallClock'

const props = defineProps<{
  treatments: Treatment[]
  /** Ids of items currently highlighted by the parent (hover linking). */
  highlightedIds?: string[]
  /** Hides destructive actions when the chart is view-only, showing history or planning. */
  readonly?: boolean
}>()

const emit = defineEmits<{
  'treatment-hover': [treatmentId: string | null]
  'arch-hover': [arch: 'upper' | 'lower' | null]
  'delete-treatment': [treatment: Treatment, label: string]
}>()

const { t, locale } = useI18n()
const { can } = usePermissions()

const openTreatmentId = ref<string | null>(null)

const globals = computed(() =>
  props.treatments.filter(tr => tr.scope === 'global_mouth' || tr.scope === 'global_arch')
)

const canDelete = computed(() =>
  !props.readonly && can(PERMISSIONS.odontogram.treatmentsWrite)
)

/**
 * In the frontend TreatmentStatus model, backend `performed` is normalized to
 * `existing`. Global treatments only have two states in this strip: planned
 * (striped) and performed (solid coloured + check icon).
 */
function isPerformed(tr: Treatment): boolean {
  return tr.status === 'existing'
}

function labelFor(tr: Treatment): string {
  const name
    = tr.catalog_item?.names?.[locale.value]
      || tr.catalog_item?.names?.es
      || tr.catalog_item?.names?.en
  if (name) {
    if (tr.scope === 'global_arch' && tr.arch) {
      const archLabel = tr.arch === 'upper'
        ? t('odontogram.globals.upperArch')
        : t('odontogram.globals.lowerArch')
      return `${name} · ${archLabel}`
    }
    return name
  }
  // Migrated free-text treatments often arrive without a catalog link
  // (Gesdén TtosMed.IdTto is null when the receptionist typed it
  // free-form). Show the notes as the label so the chip is meaningful
  // instead of repeating the placeholder "migrated" clinical_type.
  if (tr.clinical_type === 'migrated' && tr.notes) {
    const trimmed = tr.notes.trim()
    return trimmed.length > 60 ? `${trimmed.slice(0, 60)}…` : trimmed
  }
  const key = `odontogram.treatments.types.${tr.clinical_type}`
  const translated = t(key)
  return translated === key ? tr.clinical_type : translated
}

function iconFor(tr: Treatment): string {
  if (isPerformed(tr)) return 'i-lucide-check'
  if (tr.scope === 'global_arch') return 'i-lucide-layers-2'
  return 'i-lucide-scan-face'
}

function statusLabelFor(tr: Treatment): string {
  return isPerformed(tr)
    ? t('odontogram.globals.statusPerformed')
    : t('odontogram.status.planned')
}

function formatDate(dateString: string): string {
  return parseDateOnly(dateString).toLocaleDateString(intlLocale(locale.value))
}

function isHighlighted(tr: Treatment): boolean {
  return !!props.highlightedIds?.includes(tr.id)
}

function onEnter(tr: Treatment) {
  emit('treatment-hover', tr.id)
  if (tr.scope === 'global_arch' && tr.arch) {
    emit('arch-hover', tr.arch)
  }
}

function onLeave() {
  emit('treatment-hover', null)
  emit('arch-hover', null)
}

function setPopoverOpen(treatmentId: string, open: boolean) {
  if (open) {
    openTreatmentId.value = treatmentId
  } else if (openTreatmentId.value === treatmentId) {
    openTreatmentId.value = null
  }
}

function handleDelete(tr: Treatment) {
  openTreatmentId.value = null
  emit('delete-treatment', tr, labelFor(tr))
}
</script>

<template>
  <div
    v-if="globals.length > 0"
    class="global-strip"
    role="list"
    :aria-label="t('odontogram.globals.category')"
  >
    <span class="global-strip-label">
      <UIcon
        name="i-lucide-scan-face"
        class="w-3.5 h-3.5"
      />
      {{ t('odontogram.globals.category') }}
    </span>

    <UPopover
      v-for="tr in globals"
      :key="tr.id"
      :open="openTreatmentId === tr.id"
      :ui="{ content: 'p-3 min-w-56 max-w-72' }"
      @update:open="(val: boolean) => setPopoverOpen(tr.id, val)"
    >
      <button
        type="button"
        class="global-chip"
        :class="{
          'highlighted': isHighlighted(tr),
          'global-chip-performed': isPerformed(tr),
          'global-chip-planned': !isPerformed(tr)
        }"
        role="listitem"
        data-testid="global-chip"
        @mouseenter="onEnter(tr)"
        @mouseleave="onLeave"
      >
        <UIcon
          :name="iconFor(tr)"
          class="w-3.5 h-3.5 shrink-0"
          :data-testid="isPerformed(tr) ? 'global-chip-check-icon' : 'global-chip-scope-icon'"
        />
        <span>{{ labelFor(tr) }}</span>
      </button>

      <template #content>
        <div
          class="space-y-2.5"
          data-testid="global-chip-popover"
        >
          <div class="flex items-start justify-between gap-2">
            <div class="space-y-1 min-w-0">
              <div class="text-sm font-medium text-default leading-snug">
                {{ labelFor(tr) }}
              </div>
              <UBadge
                :color="isPerformed(tr) ? 'success' : 'warning'"
                variant="subtle"
                size="xs"
                data-testid="global-chip-status-badge"
              >
                <UIcon
                  :name="isPerformed(tr) ? 'i-lucide-check' : 'i-lucide-clock'"
                  class="w-3 h-3"
                />
                {{ statusLabelFor(tr) }}
              </UBadge>
            </div>
            <UButton
              icon="i-lucide-x"
              :aria-label="t('common.close')"
              color="neutral"
              variant="ghost"
              size="xs"
              class="shrink-0 -me-1 -mt-1"
              @click="openTreatmentId = null"
            />
          </div>

          <div class="space-y-1 text-xs text-subtle">
            <div class="flex items-center gap-1.5">
              <UIcon
                name="i-lucide-calendar"
                class="w-3.5 h-3.5 shrink-0"
              />
              <span>{{ formatDate(tr.performed_at || tr.recorded_at) }}</span>
            </div>
            <div
              v-if="tr.performed_by_name"
              class="flex items-center gap-1.5"
            >
              <UIcon
                name="i-lucide-user"
                class="w-3.5 h-3.5 shrink-0"
              />
              <span>{{ tr.performed_by_name }}</span>
            </div>
          </div>

          <div
            v-if="canDelete"
            class="pt-2 border-t border-default"
          >
            <UButton
              color="error"
              variant="soft"
              size="xs"
              block
              icon="i-lucide-trash-2"
              data-testid="global-chip-delete"
              @click="handleDelete(tr)"
            >
              {{ t('common.delete') }}
            </UButton>
          </div>
        </div>
      </template>
    </UPopover>
  </div>
</template>

<style scoped>
.global-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  margin-top: 8px;
  background: #F4F4F5;
  border: 1px solid #E4E4E7;
  border-radius: 8px;
}

:root.dark .global-strip {
  background: #27272A;
  border-color: #3F3F46;
}

.global-strip-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  font-weight: 500;
  color: #71717A;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  margin-inline-end: 4px;
}

:root.dark .global-strip-label {
  color: #A1A1AA;
}

.global-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 500;
  color: #3F3F46;
  background: white;
  border: 1px solid #D4D4D8;
  border-radius: 999px;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease;
}

.global-chip:hover,
.global-chip.highlighted {
  border-color: #3B82F6;
  background: #EFF6FF;
  color: #1E40AF;
  box-shadow: 0 2px 6px rgba(59, 130, 246, 0.2);
  transform: translateY(-1px);
}

.global-chip:focus-visible {
  outline: 2px solid #3B82F6;
  outline-offset: 2px;
}

:root.dark .global-chip {
  background: #18181B;
  color: #D4D4D8;
  border-color: #3F3F46;
}

:root.dark .global-chip:hover,
:root.dark .global-chip.highlighted {
  background: rgba(59, 130, 246, 0.15);
  border-color: #3B82F6;
  color: #93C5FD;
}

/* Planned treatments carry a striped accent (same convention as tooth chart). */
.global-chip.global-chip-planned {
  background: repeating-linear-gradient(
    45deg,
    white,
    white 3px,
    #F4F4F5 3px,
    #F4F4F5 6px
  );
}

:root.dark .global-chip.global-chip-planned {
  background: repeating-linear-gradient(
    45deg,
    #18181B,
    #18181B 3px,
    #27272A 3px,
    #27272A 6px
  );
}

/* Performed treatments carry a solid green style matching TreatmentBar's
   "Record as performed" toggle, plus a check icon so status does not rely on
   colour alone. */
.global-chip.global-chip-performed {
  color: #166534;
  background: #DCFCE7;
  border-color: #16A34A;
}

.global-chip.global-chip-performed:hover,
.global-chip.global-chip-performed.highlighted {
  color: #14532D;
  background: #BBF7D0;
  border-color: #15803D;
  box-shadow: 0 2px 6px rgba(22, 163, 74, 0.25);
}

:root.dark .global-chip.global-chip-performed {
  color: #86EFAC;
  background: rgba(22, 163, 74, 0.22);
  border-color: #16A34A;
}

:root.dark .global-chip.global-chip-performed:hover,
:root.dark .global-chip.global-chip-performed.highlighted {
  color: #BBF7D0;
  background: rgba(22, 163, 74, 0.34);
  border-color: #22C55E;
  box-shadow: 0 2px 6px rgba(34, 197, 94, 0.25);
}
</style>
