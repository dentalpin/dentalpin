<script setup lang="ts">
import MessagesLogView from './MessagesLogView.vue'
import PatientConsentStatusCard from './PatientConsentStatusCard.vue'

const props = defineProps<{
  ctx: { patientId: string }
}>()
</script>

<template>
  <div
    class="mt-4 space-y-4"
    data-testid="patient-messages-tab"
  >
    <PatientConsentStatusCard :patient-id="props.ctx.patientId" />
    <MessagesLogView :patient-id="props.ctx.patientId" />
  </div>
</template>
