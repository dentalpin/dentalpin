<script setup lang="ts">
/**
 * PlanDeletion - the whole "delete this plan" flow, shared by the plans list
 * and the plan detail. The parent calls ``start(planId)`` from its own
 * button. The server decides what blocks the deletion (deletion preview);
 * this component only explains it and asks what to do with the earned
 * entries.
 */
import { errorMessage } from '~~/app/utils/error'

const emit = defineEmits<{
  deleted: [planId: string]
}>()

const { t } = useI18n()
const toast = useToast()
const { format: formatCurrency } = useCurrency()
const { getDeletionPreview, deletePlan } = useTreatmentPlans()

type Preview = Awaited<ReturnType<typeof getDeletionPreview>>

const checking = ref(false)
const deletion = ref<{ planId: string, preview: Preview }>()
const actions = ref<HTMLElement>()

const blocked = computed(() => (deletion.value?.preview.blockers.length ?? 0) > 0)

async function start(planId: string) {
  if (checking.value) return
  checking.value = true
  try {
    const preview = await getDeletionPreview(planId)
    if (preview.blockers.length > 0 || preview.count > 0) {
      deletion.value = { planId, preview }
    } else if (confirm(t('treatmentPlans.confirmations.delete'))) {
      await confirmDeletion(planId)
    }
  } catch (e) {
    toast.add({
      title: t('common.error'),
      description: errorMessage(e, t('treatmentPlans.errors.delete')),
      color: 'error'
    })
  } finally {
    checking.value = false
  }
}

async function confirmDeletion(planId: string, removeEarnedEntries = false) {
  deletion.value = undefined
  if (await deletePlan(planId, removeEarnedEntries)) {
    emit('deleted', planId)
  }
}

function focusKeepEntries(event: Event) {
  event.preventDefault()
  actions.value?.querySelector('button')?.focus()
}

defineExpose({ start, checking })
</script>

<template>
  <UModal
    :open="!!deletion"
    :content="{ onOpenAutoFocus: focusKeepEntries }"
    :title="blocked ? t('treatmentPlans.deletion.blockedTitle') : t('treatmentPlans.confirmations.delete')"
    @update:open="!$event && (deletion = undefined)"
  >
    <template #body>
      <div
        v-if="deletion && blocked"
        class="space-y-3 text-sm"
      >
        <p
          v-for="code in deletion.preview.blockers"
          :key="code"
        >
          {{ t(`treatmentPlans.deletion.blockers.${code}`) }}
        </p>
      </div>
      <div
        v-else-if="deletion"
        class="space-y-3 text-sm"
      >
        <p class="font-medium">
          {{ t('treatmentPlans.deletion.summary', {
            count: deletion.preview.count,
            total: formatCurrency(deletion.preview.total)
          }, deletion.preview.count) }}
        </p>
        <p>{{ t('treatmentPlans.deletion.protection') }}</p>
        <p v-if="deletion.preview.protected_count">
          {{ t('treatmentPlans.deletion.protected', { count: deletion.preview.protected_count }, deletion.preview.protected_count) }}
        </p>
        <p v-if="deletion.preview.removable_count">
          {{ t('treatmentPlans.deletion.removable', {
            count: deletion.preview.removable_count,
            total: formatCurrency(deletion.preview.removable_total)
          }, deletion.preview.removable_count) }}
        </p>
        <UAlert
          v-if="deletion.preview.has_unlinked_invoices"
          icon="i-lucide-triangle-alert"
          color="warning"
          variant="soft"
          :description="t('treatmentPlans.deletion.unlinked')"
        />
      </div>
    </template>
    <template #footer>
      <div
        v-if="deletion && blocked"
        class="flex w-full"
      >
        <UButton
          block
          color="neutral"
          variant="soft"
          :label="t('common.close')"
          @click="deletion = undefined"
        />
      </div>
      <div
        v-else-if="deletion"
        ref="actions"
        class="flex flex-col gap-2 w-full"
      >
        <UButton
          block
          :label="t('treatmentPlans.deletion.keep')"
          @click="confirmDeletion(deletion.planId)"
        />
        <UButton
          block
          color="error"
          variant="soft"
          :disabled="deletion.preview.removable_count === 0"
          :label="t('treatmentPlans.deletion.remove')"
          @click="confirmDeletion(deletion.planId, true)"
        />
        <UButton
          block
          color="neutral"
          variant="ghost"
          :label="t('common.cancel')"
          @click="deletion = undefined"
        />
      </div>
    </template>
  </UModal>
</template>
