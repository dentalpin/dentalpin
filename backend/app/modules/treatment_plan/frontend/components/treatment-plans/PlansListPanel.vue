<script setup lang="ts">
import type { TreatmentPlan, TreatmentPlanStatus } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'
import { errorMessage } from '~~/app/utils/error'
import { parseDateOnly } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'

const props = defineProps<{
  q: string
}>()

const { t, locale } = useI18n()
const router = useRouter()
const toast = useToast()
const { can } = usePermissions()
const {
  plans,
  total,
  loading,
  fetchPlans,
  getDeletionPreview,
  deletePlan
} = useTreatmentPlans()

const { format: formatCurrency } = useCurrency()
const deletionActions = ref<HTMLElement>()
const checkingDeletion = ref(false)
const deletion = ref<{ planId: string, preview: Awaited<ReturnType<typeof getDeletionPreview>> }>()
const selectedStatuses = ref<TreatmentPlanStatus[]>([])
const currentPage = ref(1)
const pageSize = 20

const statusOptions = computed<{ label: string, value: TreatmentPlanStatus }[]>(() => [
  { label: t('treatmentPlans.status.draft'), value: 'draft' },
  { label: t('treatmentPlans.status.pending'), value: 'pending' },
  { label: t('treatmentPlans.status.active'), value: 'active' },
  { label: t('treatmentPlans.status.completed'), value: 'completed' },
  { label: t('treatmentPlans.status.closed'), value: 'closed' },
  { label: t('treatmentPlans.status.archived'), value: 'archived' }
])

async function loadPlans() {
  await fetchPlans({
    page: currentPage.value,
    page_size: pageSize,
    search: props.q || undefined,
    status: selectedStatuses.value.length > 0 ? selectedStatuses.value : undefined
  })
}

onMounted(() => {
  loadPlans()
})

watch(currentPage, () => {
  loadPlans()
})

// A search or filter change starts again from page 1: the old page may not
// exist in the filtered list. Resetting the page fires the page watcher, so
// only load here when already on page 1 (one request either way).
watch([() => props.q, selectedStatuses], () => {
  if (currentPage.value !== 1) {
    currentPage.value = 1
    return
  }
  loadPlans()
})

const totalPages = computed(() => Math.ceil(total.value / pageSize))

function createPlan() {
  router.push('/treatment-plans/new')
}

async function handleDelete(plan: TreatmentPlan, event: Event) {
  event.preventDefault()
  event.stopPropagation()
  if (checkingDeletion.value || loading.value) return
  checkingDeletion.value = true
  try {
    const preview = await getDeletionPreview(plan.id)
    if (preview.count > 0) {
      deletion.value = { planId: plan.id, preview }
    } else if (confirm(t('treatmentPlans.confirmations.delete'))) {
      await confirmDeletion(plan.id)
    }
  } catch (e) {
    toast.add({
      title: t('common.error'),
      description: errorMessage(e, t('treatmentPlans.errors.delete')),
      color: 'error'
    })
  } finally {
    checkingDeletion.value = false
  }
}

function focusKeepEntries(event: Event) {
  event.preventDefault()
  deletionActions.value?.querySelector('button')?.focus()
}

async function confirmDeletion(planId: string, removeEarnedEntries = false) {
  deletion.value = undefined
  if (!(await deletePlan(planId, removeEarnedEntries))) {
    // A plan may have been confirmed while the dialog was open.
    await loadPlans()
  }
}

function formatDate(dateStr: string): string {
  return parseDateOnly(dateStr).toLocaleDateString(intlLocale(locale.value))
}

function getPatientName(plan: TreatmentPlan): string {
  if (!plan.patient) return '-'
  return `${plan.patient.last_name}, ${plan.patient.first_name}`
}

function getItemCount(plan: TreatmentPlan): number {
  return plan.item_count || 0
}
</script>

<template>
  <div>
    <div class="flex flex-wrap gap-[var(--density-gap,0.75rem)] mb-[var(--density-gap,1rem)]">
      <USelectMenu
        v-model="selectedStatuses"
        :items="statusOptions"
        value-key="value"
        multiple
        :placeholder="t('treatmentPlans.filters.allStatuses')"
        class="w-64"
      />
    </div>

    <UCard>
      <div
        v-if="loading"
        class="space-y-3"
      >
        <USkeleton
          v-for="i in 5"
          :key="i"
          class="h-16 w-full"
        />
      </div>

      <EmptyState
        v-else-if="plans.length === 0"
        icon="i-lucide-clipboard-list"
        :title="props.q || selectedStatuses.length > 0 ? t('treatmentPlans.noItems') : t('treatmentPlans.empty')"
      >
        <template
          v-if="!props.q && selectedStatuses.length === 0 && can(PERMISSIONS.treatmentPlans.write)"
          #actions
        >
          <UButton
            color="primary"
            variant="soft"
            icon="i-lucide-plus"
            @click="createPlan"
          >
            {{ t('treatmentPlans.emptyAction') }}
          </UButton>
        </template>
      </EmptyState>

      <div
        v-else
        class="divide-y divide-[var(--color-border-subtle)]"
      >
        <ListRow
          v-for="plan in plans"
          :key="plan.id"
          :to="`/treatment-plans/${plan.id}`"
        >
          <template #title>
            <span class="tnum">{{ plan.plan_number }}</span>
            <TreatmentPlanStatusBadge :status="plan.status" />
            <span class="text-default truncate">
              {{ plan.title || t('treatmentPlans.untitled') }}
            </span>
          </template>
          <template #subtitle>
            {{ getPatientName(plan) }}
          </template>
          <template #meta>
            <span class="hidden sm:inline text-caption text-subtle tnum">
              {{ t('treatmentPlans.itemCount', { count: getItemCount(plan) }, getItemCount(plan)) }}
            </span>
            <span class="hidden sm:inline text-caption text-subtle tnum">
              {{ formatDate(plan.created_at) }}
            </span>
          </template>
          <template
            v-if="can(PERMISSIONS.treatmentPlans.write) && plan.status === 'draft'"
            #actions
          >
            <UButton
              variant="ghost"
              color="error"
              icon="i-lucide-trash-2"
              size="xs"
              :aria-label="t('treatmentPlans.delete')"
              :title="t('treatmentPlans.delete')"
              :disabled="checkingDeletion"
              @click="handleDelete(plan, $event)"
            />
          </template>
        </ListRow>
      </div>

      <PaginationBar
        v-model:page="currentPage"
        :total-pages="totalPages"
      />
    </UCard>

    <UModal
      :open="!!deletion"
      :content="{ onOpenAutoFocus: focusKeepEntries }"
      :title="t('treatmentPlans.confirmations.delete')"
      @update:open="!$event && (deletion = undefined)"
    >
      <template #body>
        <div
          v-if="deletion"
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
          v-if="deletion"
          ref="deletionActions"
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
  </div>
</template>
