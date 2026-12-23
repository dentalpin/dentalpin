<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import ConsentInboxTable from '../../components/consents/ConsentInboxTable.vue'
import ConsentLinkDialog from '../../components/consents/ConsentLinkDialog.vue'
import {
  useConsentInbox,
  type ConsentInboxRow,
  type ConsentInboxStatus,
  type ConsentInboxSummary
} from '../../composables/useConsentInbox'

const { t } = useI18n()
const { can } = usePermissions()
const api = useApi()
const toast = useToast()
const consentInbox = useConsentInbox()
const { professionals, fetchProfessionals, getProfessionalFullName } = useProfessionals()

const STATUSES: ConsentInboxStatus[] = ['missing', 'pending', 'signed', 'revoked']
const PAGE_SIZE = 20

const status = ref<ConsentInboxStatus>('missing')
const search = ref('')
const professionalId = ref<string>('all')
const dateFrom = ref('')
const dateTo = ref('')
const page = ref(1)
const rows = ref<ConsentInboxRow[]>([])
const total = ref(0)
const counts = ref<ConsentInboxSummary>({ missing: 0, pending: 0, signed: 0, revoked: 0 })
const loading = ref(true)
const failed = ref(false)
const busy = ref(false)
const linkOpen = ref(false)
const linkUrl = ref('')
const linkQr = ref('')

const canWrite = computed(() => can(PERMISSIONS.generatedDocuments.write))
const professionalItems = computed(() => [
  { label: t('documents.consents.allProfessionals'), value: 'all' },
  ...professionals.value.map(p => ({ label: getProfessionalFullName(p), value: p.id }))
])
const filters = computed(() => ({
  q: search.value.trim() || undefined,
  professional_id: professionalId.value === 'all' ? null : professionalId.value,
  from: dateFrom.value || undefined,
  to: dateTo.value || undefined
}))
const hasFilters = computed(() => !!(search.value.trim() || professionalId.value !== 'all' || dateFrom.value || dateTo.value))

let generation = 0
async function load() {
  const current = ++generation
  loading.value = true
  failed.value = false
  try {
    const [list, summary] = await Promise.all([
      consentInbox.inbox(status.value, filters.value, page.value, PAGE_SIZE),
      consentInbox.summary(filters.value)
    ])
    if (current !== generation) return
    rows.value = list.data
    total.value = list.total
    counts.value = summary
  } catch {
    if (current === generation) failed.value = true
  } finally {
    if (current === generation) loading.value = false
  }
}

let searchTimer: ReturnType<typeof setTimeout> | null = null
watch(search, () => {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    page.value = 1
    void load()
  }, 300)
})
watch([status, professionalId, dateFrom, dateTo], () => {
  page.value = 1
  void load()
})
watch(page, () => void load())

function resetFilters() {
  search.value = ''
  professionalId.value = 'all'
  dateFrom.value = ''
  dateTo.value = ''
}

function prepare(row: ConsentInboxRow) {
  const query: Record<string, string> = { patient: row.patient.id }
  if (row.template) query.template = row.template.id
  if (row.appointment) query.appointment = row.appointment.id
  if (row.professional) query.professional = row.professional.id
  if (row.treatment) query.treatment = row.treatment.id
  void navigateTo({ path: '/consents/new', query })
}

async function resend(row: ConsentInboxRow) {
  if (!row.document) return
  busy.value = true
  try {
    const result = await api.post<{ data: { url: string, qr_data_url: string } }>(
      `/api/v1/documents/consents/${row.document.id}/links?purpose=sign`, {}
    )
    linkUrl.value = result.data.url
    linkQr.value = result.data.qr_data_url
    linkOpen.value = true
    await load()
  } finally { busy.value = false }
}

async function remove(row: ConsentInboxRow) {
  if (!row.document) return
  if (!window.confirm(t('documents.consents.confirmDelete', { title: row.document.title }))) return
  busy.value = true
  try {
    await api.del(`/api/v1/documents/consents/${row.document.id}`, { errorToast: false })
    toast.add({ title: t('documents.consents.deleted'), color: 'success' })
  } catch {
    toast.add({ title: t('documents.consent.deleteFailed'), color: 'error' })
  } finally { busy.value = false }
  await load()
}

async function viewPdf(row: ConsentInboxRow) {
  if (!row.document) return
  const purpose = row.status === 'revoked' ? 'revoke' : 'sign'
  const response = await api.raw(`/api/v1/documents/consents/${row.document.id}/evidence/${purpose}/download`)
  if (!response.ok) {
    toast.add({ title: t('documents.consent.noEvidence'), color: 'error' })
    return
  }
  const url = URL.createObjectURL(await response.blob())
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

// Coming back from the wizard (or another tab) shows fresh numbers.
function onVisible() {
  if (document.visibilityState === 'visible') void load()
}
onMounted(() => {
  void fetchProfessionals()
  void load()
  document.addEventListener('visibilitychange', onVisible)
})
onActivated(() => void load())
onUnmounted(() => document.removeEventListener('visibilitychange', onVisible))
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="text-2xl font-bold">
          {{ t('documents.consents.title') }}
        </h1>
        <p class="text-sm text-muted-foreground">
          {{ t('documents.consents.subtitle') }}
        </p>
      </div>
      <UButton
        v-if="canWrite"
        icon="i-lucide-plus"
        to="/consents/new"
        data-testid="consents-new"
      >
        {{ t('documents.consents.new') }}
      </UButton>
    </div>

    <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <button
        v-for="key in STATUSES"
        :key="key"
        type="button"
        class="rounded-lg border p-3 text-left transition"
        :class="[
          status === key ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'border-default hover:bg-elevated/50',
          key === 'missing' && counts.missing > 0 ? 'border-warning' : ''
        ]"
        :data-testid="`consents-tile-${key}`"
        @click="status = key"
      >
        <span class="block text-xs uppercase text-muted-foreground">{{ t(`documents.consents.tiles.${key}`) }}</span>
        <span
          class="block text-2xl font-bold"
          :class="key === 'missing' && counts.missing > 0 ? 'text-warning' : ''"
          :data-testid="`consents-count-${key}`"
        >{{ counts[key] }}</span>
        <span class="block text-xs text-muted-foreground">{{ t(`documents.consents.tilesHint.${key}`) }}</span>
      </button>
    </div>

    <div class="flex flex-wrap items-end gap-3">
      <UInput
        v-model="search"
        icon="i-lucide-search"
        :placeholder="t('documents.consents.search')"
        class="w-64"
        data-testid="consents-search"
      />
      <USelect
        v-model="professionalId"
        :items="professionalItems"
        class="w-56"
        data-testid="consents-professional"
      />
      <UFormField :label="t('documents.consents.from')">
        <UInput
          v-model="dateFrom"
          type="date"
          data-testid="consents-from"
        />
      </UFormField>
      <UFormField :label="t('documents.consents.to')">
        <UInput
          v-model="dateTo"
          type="date"
          data-testid="consents-to"
        />
      </UFormField>
      <UButton
        v-if="hasFilters"
        variant="ghost"
        @click="resetFilters"
      >
        {{ t('documents.consents.resetFilters') }}
      </UButton>
    </div>

    <div
      v-if="loading && rows.length === 0"
      class="space-y-2"
    >
      <USkeleton
        v-for="i in 4"
        :key="i"
        class="h-14 w-full"
      />
    </div>
    <p
      v-else-if="failed"
      role="alert"
      class="text-error"
    >
      {{ t('documents.consents.loadFailed') }}
    </p>
    <div
      v-else-if="rows.length === 0"
      class="rounded-lg border border-dashed border-default py-12 text-center text-muted-foreground"
      data-testid="consents-empty"
    >
      {{ t(`documents.consents.empty.${status}`) }}
    </div>
    <ConsentInboxTable
      v-else
      :rows="rows"
      :can-write="canWrite"
      :busy="busy"
      @prepare="prepare"
      @resend="resend"
      @view-pdf="viewPdf"
      @remove="remove"
    />

    <UPagination
      v-if="total > PAGE_SIZE"
      v-model:page="page"
      :items-per-page="PAGE_SIZE"
      :total="total"
    />

    <ConsentLinkDialog
      v-model:open="linkOpen"
      :url="linkUrl"
      :qr="linkQr"
    />
  </div>
</template>
