<script setup lang="ts">
import { computed, ref } from 'vue'
import type { RecallReason } from '../composables/useRecalls'

// Slot entry into `odontogram.condition.actions`. Hosts pass
// ``{ treatmentId, patientId, toothNumber?, status?, treatmentCategoryKey? }``.
// The button reads patient + category from the ctx only: it used to
// fetch ``GET /odontogram/treatments/{id}``, which needs
// ``odontogram.treatments.read`` and answered 403 for the hygienist,
// assistant and receptionist who hold ``recalls.write`` (#1272).
const props = defineProps<{
  ctx: {
    treatmentId?: string
    patientId?: string | null
    toothNumber?: number | null
    status?: string
    treatmentCategoryKey?: string | null
  }
}>()

const { t } = useI18n()

const open = ref(false)
// Mount the modal on first click only: plan lists render one button per item.
const opened = ref(false)

function onClick() {
  opened.value = true
  open.value = true
}

const treatmentId = computed(() => props.ctx?.treatmentId ?? null)
const patientId = computed(() => props.ctx?.patientId ?? null)
const treatmentCategoryKey = computed(() => props.ctx?.treatmentCategoryKey ?? null)

const reason = computed<RecallReason>(() => {
  switch (treatmentCategoryKey.value) {
    case 'preventivo': return 'hygiene'
    case 'ortodoncia': return 'ortho_review'
    case 'cirugia': return 'post_op'
    case 'implantes': return 'implant_review'
    default: return 'treatment_followup'
  }
})
</script>

<template>
  <div v-if="treatmentId && patientId">
    <UButton
      icon="i-lucide-bell-plus"
      :aria-label="t('recalls.setRecall')"
      size="xs"
      color="neutral"
      variant="ghost"
      :title="t('recalls.setRecall')"
      @click="onClick"
    />
    <SetRecallModal
      v-if="opened"
      v-model:open="open"
      :patient-id="patientId"
      :initial-reason="reason"
      :initial-treatment-id="treatmentId"
      :initial-treatment-category-key="treatmentCategoryKey"
    />
  </div>
</template>
