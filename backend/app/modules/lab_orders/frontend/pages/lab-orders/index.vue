<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import { useLabOrders, type LabOrder, type OrderStatus } from '../../composables/useLabOrders'

definePageMeta({ middleware: ['auth'] })

const { t } = useI18n()
const { can } = usePermissions()
const api = useLabOrders()
const loading = ref(false)
const orders = ref<Awaited<ReturnType<typeof api.list>>['data']>([])
const total = ref(0)
const page = ref(1)
const PAGE_SIZE = 20
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const statuses: OrderStatus[] = ['sent', 'in_progress', 'ready', 'received', 'cancelled']

if (!can(PERMISSIONS.labOrders.read)) await navigateTo('/')

async function load() {
  loading.value = true
  try {
    const response = await api.list({ page: page.value, page_size: PAGE_SIZE })
    orders.value = response.data
    total.value = response.total
  } finally {
    loading.value = false
  }
}

function onPage(p: number) {
  page.value = p
  load()
}

// #1428: every field entered on the new-order form, read-only.
const selected = ref<LabOrder | null>(null)
const detailsOpen = computed({
  get: () => selected.value !== null,
  set: (open: boolean) => {
    if (!open) selected.value = null
  }
})
const detailRows = computed(() => {
  const o = selected.value
  if (!o) return []
  return [
    { key: 'patient', label: t('labOrders.patient'), value: o.patient_name },
    { key: 'lab', label: t('labOrders.lab'), value: o.lab_contact_name },
    { key: 'workType', label: t('labOrders.workType'), value: t(`labOrders.workTypes.${o.work_type}`) },
    { key: 'tooth', label: t('labOrders.tooth'), value: o.tooth_reference },
    {
      key: 'impressionType',
      label: t('labOrders.impressionType'),
      value: o.impression_type ? t(`labOrders.impressionTypes.${o.impression_type}`) : null
    },
    { key: 'antagonistInfo', label: t('labOrders.antagonistInfo'), value: o.antagonist_info },
    { key: 'shade', label: t('labOrders.shade'), value: o.shade },
    { key: 'status', label: t('labOrders.status'), value: t(`labOrders.statuses.${o.status}`) },
    { key: 'sentDate', label: t('labOrders.sentDate'), value: o.sent_date },
    { key: 'expectedDate', label: t('labOrders.expectedDate'), value: o.expected_date },
    { key: 'receivedDate', label: t('labOrders.receivedDate'), value: o.received_date },
    { key: 'notes', label: t('labOrders.notes'), value: o.notes }
  ]
})

async function updateStatus(id: string, status: OrderStatus) {
  await api.update(id, { status })
  await load()
}

onMounted(load)
</script>

<template>
  <div class="p-4 space-y-4">
    <div class="flex items-center justify-between">
      <h1 class="text-h2 text-default">
        {{ t('labOrders.title') }}
      </h1>
      <UButton
        v-if="can(PERMISSIONS.labOrders.write)"
        to="/lab-orders/new"
        icon="i-lucide-plus"
      >
        {{ t('labOrders.add') }}
      </UButton>
    </div>
    <div
      v-if="loading"
      class="text-caption text-subtle"
    >
      {{ t('labOrders.loading') }}
    </div>
    <UTable
      v-else
      :data="orders"
      :columns="[
        { accessorKey: 'patient_name', header: t('labOrders.patient') },
        { accessorKey: 'lab_contact_name', header: t('labOrders.lab') },
        { accessorKey: 'work_type', header: t('labOrders.workType') },
        { accessorKey: 'sent_date', header: t('labOrders.sentDate') },
        { accessorKey: 'expected_date', header: t('labOrders.expectedDate') },
        { accessorKey: 'status', header: t('labOrders.status') },
        { id: 'details', header: '' }
      ]"
    >
      <template #details-cell="{ row }">
        <UButton
          variant="ghost"
          size="sm"
          icon="i-lucide-eye"
          :aria-label="t('labOrders.details')"
          :data-testid="`lab-order-details-${row.original.id}`"
          @click="selected = row.original"
        >
          {{ t('labOrders.details') }}
        </UButton>
      </template>
      <template #work_type-cell="{ row }">
        {{ t(`labOrders.workTypes.${row.original.work_type}`) }}
      </template>
      <template #status-cell="{ row }">
        <USelect
          v-if="can(PERMISSIONS.labOrders.write)"
          :model-value="row.original.status"
          :items="statuses.map(value => ({ value, label: t(`labOrders.statuses.${value}`) }))"
          @update:model-value="value => updateStatus(row.original.id, value as OrderStatus)"
        />
        <UBadge
          v-else
          variant="subtle"
        >
          {{ t(`labOrders.statuses.${row.original.status}`) }}
        </UBadge>
      </template>
    </UTable>

    <PaginationBar
      :page="page"
      :total-pages="totalPages"
      :total="total"
      :page-size="PAGE_SIZE"
      @update:page="onPage"
    />

    <UModal v-model:open="detailsOpen">
      <template #content>
        <div
          v-if="selected"
          class="p-4 space-y-4"
          data-testid="lab-order-details"
        >
          <h2 class="text-h3 text-default">
            {{ t('labOrders.detailsTitle') }}
          </h2>
          <dl class="grid grid-cols-1 sm:grid-cols-3 gap-x-4 gap-y-2">
            <template
              v-for="item in detailRows"
              :key="item.key"
            >
              <dt class="text-caption text-subtle">
                {{ item.label }}
              </dt>
              <dd
                class="sm:col-span-2 text-default whitespace-pre-line break-words"
                :data-testid="`lab-order-detail-${item.key}`"
              >
                {{ item.value || '—' }}
              </dd>
            </template>
          </dl>
          <div class="flex justify-end">
            <UButton
              variant="ghost"
              @click="selected = null"
            >
              {{ t('labOrders.close') }}
            </UButton>
          </div>
        </div>
      </template>
    </UModal>
  </div>
</template>
