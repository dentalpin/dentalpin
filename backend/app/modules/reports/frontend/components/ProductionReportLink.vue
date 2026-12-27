<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'

defineProps<{ ctx: { from: string | null, to: string | null } }>()
const { t } = useI18n()
const { can } = usePermissions()
</script>

<template>
  <UButton
    v-if="can(PERMISSIONS.reports.productionRead)"
    icon="i-lucide-list-checks"
    color="neutral"
    variant="outline"
    :to="{
      path: '/reports/payments/production-by-professional',
      query: { from: ctx.from || undefined, to: ctx.to || undefined }
    }"
  >
    {{ t('productionReport.title') }}
  </UButton>
</template>
