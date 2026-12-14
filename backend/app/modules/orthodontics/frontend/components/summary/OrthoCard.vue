<script setup lang="ts">
/**
 * Patient summary mini-card: active orthodontic case at a glance.
 * Rendered only when a case exists (L10: failures must render).
 */
import { useOrthodontics, type OrthoCase } from '../../composables/useOrthodontics'
import { orthoMonth } from '../../utils/orthoMonth'

// `patient.summary.cards` renders entries with a `ctx` prop (see the
// agenda / odontogram summary cards). A missing patient id must never
// fall back to the clinic-wide active-case list.
const props = defineProps<{ ctx: { patient: { id: string } } }>()
const patientId = computed(() => props.ctx?.patient?.id)

const { t } = useI18n()
const { listCases } = useOrthodontics()

const active = ref<OrthoCase | null>(null)

async function load(id: string | undefined) {
  active.value = null
  if (!id) return
  try {
    const rows = await listCases({ patient_id: id })
    active.value = rows.find(c => c.patient_id === id && (c.status === 'active' || c.status === 'paused')) || null
  } catch {
    active.value = null
  }
}

watch(patientId, id => load(id), { immediate: true })
</script>

<template>
  <UCard v-if="active">
    <template #header>
      <span class="font-semibold">{{ t('orthodontics.card.title') }}</span>
    </template>
    <div class="text-sm">
      {{ t(`orthodontics.appliance.${active.appliance_type}`) }} ·
      {{ t(`orthodontics.status.${active.status}`) }}
      <span v-if="active.estimated_months">
        · {{ t('orthodontics.inbox.monthOf', { x: orthoMonth(active.start_date), n: active.estimated_months }) }}
      </span>
    </div>
    <template #footer>
      <UButton
        size="sm"
        variant="soft"
        :to="`/orthodontics?case_id=${active.id}`"
      >
        {{ t('orthodontics.card.view') }}
      </UButton>
    </template>
  </UCard>
</template>
