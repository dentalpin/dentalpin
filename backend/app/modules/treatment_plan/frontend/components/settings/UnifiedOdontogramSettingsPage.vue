<script setup lang="ts">
import { useUnifiedOdontogramSetting } from '../../composables/useUnifiedOdontogramSetting'

const { t } = useI18n()
const toast = useToast()
const { enabled, saving, load, save } = useUnifiedOdontogramSetting()

const loading = ref(true)

onMounted(async () => {
  try {
    await load(true)
  } finally {
    loading.value = false
  }
})

async function handleToggle(value: boolean) {
  try {
    await save(value)
    toast.add({
      title: t('treatmentPlans.unifiedOdontogram.settings.saved'),
      color: 'success'
    })
  } catch {
    // useApi already toasts API errors; leave the switch at the persisted state.
  }
}
</script>

<template>
  <div class="space-y-4">
    <USkeleton
      v-if="loading"
      class="h-44 w-full"
    />

    <UCard v-else>
      <div class="space-y-4">
        <p class="text-sm text-default">
          {{ t('treatmentPlans.unifiedOdontogram.settings.intro') }}
        </p>

        <div class="space-y-2">
          <h3 class="text-sm font-medium text-default">
            {{ t('treatmentPlans.unifiedOdontogram.settings.changesHeading') }}
          </h3>
          <ul class="list-disc ps-5 space-y-1 text-sm text-muted">
            <li>{{ t('treatmentPlans.unifiedOdontogram.settings.changePlan') }}</li>
            <li>{{ t('treatmentPlans.unifiedOdontogram.settings.changeExisting') }}</li>
            <li>{{ t('treatmentPlans.unifiedOdontogram.settings.changeReversible') }}</li>
          </ul>
          <p class="text-xs text-muted">
            {{ t('treatmentPlans.unifiedOdontogram.settings.limitations') }}
          </p>
        </div>

        <div class="flex items-start justify-between gap-4 border-t border-default pt-4">
          <div class="space-y-1">
            <div class="text-sm font-medium text-default">
              {{ t('treatmentPlans.unifiedOdontogram.settings.toggleLabel') }}
            </div>
            <p class="text-xs text-muted">
              {{ t('treatmentPlans.unifiedOdontogram.settings.toggleDescription') }}
            </p>
          </div>
          <USwitch
            :model-value="enabled"
            :disabled="saving"
            data-testid="unified-odontogram-settings-switch"
            @update:model-value="handleToggle"
          />
        </div>
      </div>
    </UCard>
  </div>
</template>
