<script setup lang="ts">
import type { PerformedTreatmentRow, ReassignPerformerItem } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'

definePageMeta({
  middleware: 'auth'
})

const { t, locale } = useI18n()
const { can } = usePermissions()
const api = useApi()
const toast = useToast()
const { fetchPerformedTreatments, bulkReassignPerformer } = useTreatments()

const canReassign = computed(() => can(PERMISSIONS.clinical.performerReassign))

// Filters
const performedByFilter = ref<string>('non_professional')
const dateFrom = ref<string>('')
const dateTo = ref<string>('')
const patientIdFilter = ref<string>('')
const page = ref(1)
const pageSize = 50

// Data
const rows = ref<PerformedTreatmentRow[]>([])
const total = ref(0)
const loading = ref(false)
const professionals = ref<Array<{ id: string, first_name: string, last_name: string }>>([])

// Selection (keyed by `${treatment_id}:${source_session_id ?? 'single'}`)
const selectedKeys = ref<Set<string>>(new Set())
const manualPerformerId = ref<string | null>(null)

// Confirmation modal state
const confirmOpen = ref(false)
const confirmMode = ref<'manual' | 'suggestions'>('manual')
const submitting = ref(false)

function rowKey(row: PerformedTreatmentRow): string {
  return `${row.treatment_id}:${row.source_session_id ?? 'single'}`
}

const selectedRows = computed(() =>
  rows.value.filter(r => selectedKeys.value.has(rowKey(r)))
)

const selectedWithSuggestion = computed(() =>
  selectedRows.value.filter(r => r.suggested_professional_id !== null)
)

const selectedWithoutSuggestionCount = computed(
  () => selectedRows.value.length - selectedWithSuggestion.value.length
)

const allVisibleSelected = computed(
  () => rows.value.length > 0 && rows.value.every(r => selectedKeys.value.has(rowKey(r)))
)

const filterOptions = computed(() => [
  { value: 'non_professional', label: t('odontogram.reassignPerformer.filters.nonProfessional') },
  { value: 'unassigned', label: t('odontogram.reassignPerformer.filters.unassigned') },
  { value: 'all', label: t('odontogram.reassignPerformer.filters.all') },
  ...professionals.value.map(p => ({
    value: p.id,
    label: `${p.first_name} ${p.last_name}`.trim()
  }))
])

const manualPerformerName = computed(() => {
  if (!manualPerformerId.value) return ''
  const found = professionals.value.find(p => p.id === manualPerformerId.value)
  return found ? `${found.first_name} ${found.last_name}`.trim() : ''
})

function toggleRow(row: PerformedTreatmentRow) {
  const key = rowKey(row)
  const next = new Set(selectedKeys.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  selectedKeys.value = next
}

function toggleSelectAll() {
  if (allVisibleSelected.value) {
    selectedKeys.value = new Set()
  } else {
    selectedKeys.value = new Set(rows.value.map(rowKey))
  }
}

function formatDateTime(iso: string): string {
  try {
    return new Intl.DateTimeFormat(locale.value, {
      dateStyle: 'short',
      timeStyle: 'short'
    }).format(new Date(iso))
  } catch {
    return iso.slice(0, 10)
  }
}

async function loadProfessionals() {
  try {
    const res = await api.get<{ data: Array<{ id: string, first_name: string, last_name: string }> }>(
      '/api/v1/auth/professionals'
    )
    professionals.value = res.data || []
  } catch {
    professionals.value = []
  }
}

async function loadRows() {
  if (!canReassign.value) return
  loading.value = true
  try {
    const res = await fetchPerformedTreatments({
      performed_by: performedByFilter.value === 'all' ? null : performedByFilter.value,
      date_from: dateFrom.value || null,
      date_to: dateTo.value || null,
      patient_id: patientIdFilter.value.trim() || null,
      page: page.value,
      page_size: pageSize
    })
    rows.value = res.data
    total.value = res.total
    selectedKeys.value = new Set()
  } catch (err) {
    console.error('Error loading performed treatments:', err)
    toast.add({
      title: t('common.error'),
      description: t('odontogram.reassignPerformer.loadError'),
      color: 'error'
    })
  } finally {
    loading.value = false
  }
}

function applyFilters() {
  page.value = 1
  loadRows()
}

function openManualConfirm() {
  if (selectedRows.value.length === 0 || !manualPerformerId.value) return
  confirmMode.value = 'manual'
  confirmOpen.value = true
}

function openSuggestionsConfirm() {
  if (selectedWithSuggestion.value.length === 0) return
  confirmMode.value = 'suggestions'
  confirmOpen.value = true
}

async function executeConfirmedReassignment() {
  submitting.value = true
  try {
    let totalUpdated = 0
    if (confirmMode.value === 'manual') {
      if (!manualPerformerId.value || selectedRows.value.length === 0) return
      const items: ReassignPerformerItem[] = selectedRows.value.map(r => ({
        treatment_id: r.treatment_id,
        source_session_id: r.source_session_id
      }))
      const res = await bulkReassignPerformer(items, manualPerformerId.value)
      totalUpdated = res.updated_count
    } else {
      // Group ONLY selected rows that have a suggestion by suggested_professional_id.
      // Rows without a suggestion or unselected rows are NEVER touched.
      const byProf = new Map<string, ReassignPerformerItem[]>()
      for (const row of selectedWithSuggestion.value) {
        if (!row.suggested_professional_id) continue
        const list = byProf.get(row.suggested_professional_id) ?? []
        list.push({
          treatment_id: row.treatment_id,
          source_session_id: row.source_session_id
        })
        byProf.set(row.suggested_professional_id, list)
      }
      for (const [profId, items] of byProf.entries()) {
        const res = await bulkReassignPerformer(items, profId)
        totalUpdated += res.updated_count
      }
    }
    confirmOpen.value = false
    toast.add({
      title: t('odontogram.reassignPerformer.bulkSuccess', { count: totalUpdated }),
      color: 'success'
    })
    await loadRows()
  } catch (err) {
    console.error('Error in bulk performer reassignment:', err)
    toast.add({
      title: t('common.error'),
      description: t('odontogram.reassignPerformer.error'),
      color: 'error'
    })
  } finally {
    submitting.value = false
  }
}

watch(page, () => {
  loadRows()
})

onMounted(async () => {
  if (!canReassign.value) return
  await Promise.all([loadProfessionals(), loadRows()])
})
</script>

<template>
  <div class="p-6 max-w-7xl mx-auto space-y-6">
    <!-- Header -->
    <div>
      <h1 class="text-2xl font-bold text-default">
        {{ t('odontogram.reassignPerformer.pageTitle') }}
      </h1>
      <p class="text-sm text-muted mt-1">
        {{ t('odontogram.reassignPerformer.pageSubtitle') }}
      </p>
    </div>

    <!-- Permission guard -->
    <UAlert
      v-if="!canReassign"
      color="warning"
      variant="subtle"
      icon="i-lucide-shield-alert"
      :title="t('odontogram.reassignPerformer.noPermissionTitle')"
      :description="t('odontogram.reassignPerformer.noPermissionDescription')"
      data-testid="no-permission-alert"
    />

    <template v-else>
      <!-- Filters card -->
      <UCard>
        <div class="grid grid-cols-1 md:grid-cols-4 gap-4 items-end">
          <UFormField :label="t('odontogram.reassignPerformer.filters.professionalLabel')">
            <USelect
              v-model="performedByFilter"
              :items="filterOptions"
              value-key="value"
              label-key="label"
              class="w-full"
            />
          </UFormField>
          <UFormField :label="t('odontogram.reassignPerformer.filters.dateFrom')">
            <UInput
              v-model="dateFrom"
              type="date"
              class="w-full"
            />
          </UFormField>
          <UFormField :label="t('odontogram.reassignPerformer.filters.dateTo')">
            <UInput
              v-model="dateTo"
              type="date"
              class="w-full"
            />
          </UFormField>
          <div class="flex gap-2">
            <UButton
              color="primary"
              icon="i-lucide-filter"
              :loading="loading"
              @click="applyFilters"
            >
              {{ t('odontogram.reassignPerformer.filters.apply') }}
            </UButton>
          </div>
        </div>
      </UCard>

      <!-- Bulk actions bar -->
      <UCard>
        <div class="flex flex-wrap items-center justify-between gap-4">
          <div class="flex items-center gap-3">
            <UBadge
              color="neutral"
              variant="subtle"
              size="md"
            >
              {{ t('odontogram.reassignPerformer.selectedCount', { count: selectedRows.length }) }}
            </UBadge>
            <UButton
              color="primary"
              variant="soft"
              icon="i-lucide-sparkles"
              :disabled="selectedWithSuggestion.length === 0"
              data-testid="apply-suggestions-btn"
              @click="openSuggestionsConfirm"
            >
              {{ t('odontogram.reassignPerformer.applySuggestions', { count: selectedWithSuggestion.length }) }}
            </UButton>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <div class="w-60">
              <PerformedBySelect
                v-model="manualPerformerId"
                :default-to-current="false"
                :placeholder="t('odontogram.reassignPerformer.selectProfessional')"
              />
            </div>
            <UButton
              color="primary"
              icon="i-lucide-user-check"
              :disabled="selectedRows.length === 0 || !manualPerformerId"
              data-testid="assign-manual-btn"
              @click="openManualConfirm"
            >
              {{ t('odontogram.reassignPerformer.assignButton') }}
            </UButton>
          </div>
        </div>
      </UCard>

      <!-- Ledger rows table -->
      <UCard>
        <div
          v-if="loading"
          class="space-y-3 py-4"
        >
          <USkeleton class="h-10 w-full" />
          <USkeleton class="h-10 w-full" />
          <USkeleton class="h-10 w-full" />
        </div>

        <div
          v-else-if="rows.length === 0"
          class="text-center py-10 text-muted"
        >
          {{ t('odontogram.reassignPerformer.empty') }}
        </div>

        <div
          v-else
          class="overflow-x-auto"
        >
          <table class="w-full text-sm">
            <thead>
              <tr class="border-b border-default text-left text-muted">
                <th class="py-2.5 px-3 w-10">
                  <input
                    type="checkbox"
                    :checked="allVisibleSelected"
                    :aria-label="t('odontogram.reassignPerformer.selectAll')"
                    class="rounded border-default"
                    @change="toggleSelectAll"
                  >
                </th>
                <th class="py-2.5 px-3">
                  {{ t('odontogram.reassignPerformer.columns.patient') }}
                </th>
                <th class="py-2.5 px-3">
                  {{ t('odontogram.reassignPerformer.columns.treatment') }}
                </th>
                <th class="py-2.5 px-3">
                  {{ t('odontogram.reassignPerformer.columns.session') }}
                </th>
                <th class="py-2.5 px-3">
                  {{ t('odontogram.reassignPerformer.columns.date') }}
                </th>
                <th class="py-2.5 px-3">
                  {{ t('odontogram.reassignPerformer.columns.currentProfessional') }}
                </th>
                <th class="py-2.5 px-3">
                  {{ t('odontogram.reassignPerformer.columns.suggestion') }}
                </th>
              </tr>
            </thead>
            <tbody class="divide-y divide-default">
              <tr
                v-for="row in rows"
                :key="rowKey(row)"
                class="hover:bg-surface-muted/50 transition-colors"
                :data-testid="`performed-row-${row.earned_entry_id}`"
              >
                <td class="py-2.5 px-3">
                  <input
                    type="checkbox"
                    :checked="selectedKeys.has(rowKey(row))"
                    class="rounded border-default"
                    @change="toggleRow(row)"
                  >
                </td>
                <td class="py-2.5 px-3 font-medium text-default">
                  {{ row.patient_name }}
                </td>
                <td class="py-2.5 px-3 text-default">
                  {{ row.treatment_name }}
                </td>
                <td class="py-2.5 px-3 text-muted">
                  {{ row.session_description || t('odontogram.reassignPerformer.singleTreatment') }}
                </td>
                <td class="py-2.5 px-3 text-muted whitespace-nowrap">
                  {{ formatDateTime(row.performed_at) }}
                </td>
                <td class="py-2.5 px-3">
                  <UBadge
                    v-if="!row.performed_by"
                    color="warning"
                    variant="subtle"
                    size="xs"
                  >
                    {{ t('odontogram.reassignPerformer.unassigned') }}
                  </UBadge>
                  <div
                    v-else
                    class="flex items-center gap-1.5"
                  >
                    <span class="text-default">{{ row.performed_by_name }}</span>
                    <UBadge
                      v-if="!row.performed_by_is_professional"
                      color="warning"
                      variant="subtle"
                      size="xs"
                    >
                      {{ t('odontogram.reassignPerformer.nonProfessionalBadge') }}
                    </UBadge>
                  </div>
                </td>
                <td class="py-2.5 px-3">
                  <UBadge
                    v-if="row.suggested_professional_id"
                    color="info"
                    variant="subtle"
                    size="xs"
                  >
                    {{ row.suggested_professional_name }}
                  </UBadge>
                  <span
                    v-else
                    class="text-subtle"
                  >—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- Pagination -->
        <div
          v-if="total > pageSize"
          class="flex justify-end pt-4 border-t border-default mt-4"
        >
          <UPagination
            v-model:page="page"
            :total="total"
            :items-per-page="pageSize"
          />
        </div>
      </UCard>
    </template>

    <!-- Confirmation modal -->
    <UModal v-model:open="confirmOpen">
      <template #content>
        <UCard>
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('odontogram.reassignPerformer.confirmTitle') }}
            </h3>
          </template>

          <div class="space-y-3 text-sm text-default">
            <p v-if="confirmMode === 'manual'">
              {{
                t('odontogram.reassignPerformer.confirmManualBody', {
                  count: selectedRows.length,
                  professional: manualPerformerName
                })
              }}
            </p>
            <template v-else>
              <p>
                {{
                  t('odontogram.reassignPerformer.confirmSuggestionsBody', {
                    count: selectedWithSuggestion.length
                  })
                }}
              </p>
              <p
                v-if="selectedWithoutSuggestionCount > 0"
                class="text-muted"
              >
                {{
                  t('odontogram.reassignPerformer.confirmUntouchedNote', {
                    count: selectedWithoutSuggestionCount
                  })
                }}
              </p>
            </template>
          </div>

          <template #footer>
            <div class="flex justify-end gap-2">
              <UButton
                color="neutral"
                variant="outline"
                :disabled="submitting"
                @click="confirmOpen = false"
              >
                {{ t('common.cancel') }}
              </UButton>
              <UButton
                color="primary"
                :loading="submitting"
                data-testid="confirm-bulk-reassign-btn"
                @click="executeConfirmedReassignment"
              >
                {{ t('odontogram.reassignPerformer.confirmAction') }}
              </UButton>
            </div>
          </template>
        </UCard>
      </template>
    </UModal>
  </div>
</template>
