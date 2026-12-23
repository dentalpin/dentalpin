<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import ConsentProfessionalSelect from './ConsentProfessionalSelect.vue'
import ConsentReadinessPanel, { type ConsentOverridesPayload } from './ConsentReadinessPanel.vue'

interface ConsentTemplate { id: string, title: string, body: string, is_active?: boolean, purpose?: string }
interface ConsentDocument {
  id: string
  title: string
  status: string
  professional_id?: string | null
  content: { text?: string }
  signed: boolean
  revoked: boolean
  evidenceAvailable: boolean
  deletable: boolean
}
interface ConsentSignatureStatus { id: string, signed: boolean, revoked: boolean, deletable?: boolean }
interface PendingReadiness {
  documentId: string
  missingVariables: string[]
}

const props = defineProps<{ ctx: { patient: { id: string } } }>()
const { t, locale } = useI18n()
const api = useApi()
const { can } = usePermissions()
const templates = ref<ConsentTemplate[]>([])
const documents = ref<ConsentDocument[]>([])
const templateId = ref('')
const professionalId = ref<string | null>(null)
const pendingReadiness = ref<PendingReadiness | null>(null)
const blanksWarning = ref(false)
const editingConsent = ref('')
const consentTitle = ref('')
const consentText = ref('')
const signingUrl = ref('')
const qrImage = ref('')
const qrOpen = ref(false)
const templateOptions = computed(() =>
  templates.value
    .filter(item => item.is_active !== false)
    .map(item => ({ label: item.title, value: item.id }))
)
// Only treatment consents name a practitioner (the others are the clinic's, as data controller).
const needsProfessional = computed(() => {
  const tpl = templates.value.find(item => item.id === templateId.value)
  return !tpl || !tpl.purpose || tpl.purpose === 'treatment'
})
const canWritePatient = computed(() => can(PERMISSIONS.patients.write))
const message = ref('')
const busy = ref(false)
const toast = useToast()
// The tablet signs on another device: poll while the QR is open so the card
// flips to signed/revoked and the dialog closes without a manual reload.
const pendingLink = ref<{ id: string, purpose: 'sign' | 'revoke' } | null>(null)
let pollTimer: ReturnType<typeof setInterval> | undefined
watch(qrOpen, (open) => {
  clearInterval(pollTimer)
  if (!open) {
    pendingLink.value = null
    return
  }
  pollTimer = setInterval(async () => {
    await refresh()
    const pending = pendingLink.value
    const doc = pending && documents.value.find(d => d.id === pending.id)
    if (!doc || !pending) return
    if (pending.purpose === 'sign' ? doc.signed && doc.evidenceAvailable : doc.revoked) {
      qrOpen.value = false
      message.value = ''
      blanksWarning.value = false
      toast.add({ title: t(pending.purpose === 'sign' ? 'documents.consent.signedToast' : 'documents.consent.revoked'), color: 'success' })
    }
  }, 3000)
})
onUnmounted(() => clearInterval(pollTimer))

async function refresh() {
  const [a, b, signatureStatus] = await Promise.all([
    api.get<{ data: ConsentTemplate[] }>('/api/v1/documents/consent-templates'),
    api.get<{ data: ConsentDocument[] }>('/api/v1/documents', { query: {
      patient_id: props.ctx.patient.id, document_type: 'informed_consent', page_size: 100
    } }),
    api.get<{ data: ConsentSignatureStatus[] }>('/api/v1/documents/consents/signature-status', {
      query: { patient_id: props.ctx.patient.id }, errorToast: false
    }).catch(() => null)
  ])
  templates.value = a.data
  const statusById = new Map(signatureStatus?.data.map(item => [item.id, item]))
  documents.value = b.data.map((doc) => {
    const state = statusById.get(doc.id)
    // Do not offer edits if signature state could not be verified.
    return {
      ...doc,
      signed: state?.signed ?? true,
      revoked: state?.revoked ?? false,
      evidenceAvailable: state !== undefined,
      deletable: state?.deletable === true
    }
  })
}

async function create() {
  if (!templateId.value || (needsProfessional.value && !professionalId.value)) return
  busy.value = true
  blanksWarning.value = false
  try {
    const result = await api.post<{
      data: { id: string, missing_variables?: string[], unknown_variables?: string[] }
    }>('/api/v1/documents/consents', {
      patient_id: props.ctx.patient.id,
      template_id: templateId.value,
      professional_id: needsProfessional.value ? professionalId.value : undefined
    })
    const unknown = result.data.unknown_variables
    if (unknown?.length) {
      toast.add({ title: t('documents.consent.unknownVariables', { names: unknown.join(', ') }), color: 'warning' })
    }
    const missing = result.data.missing_variables ?? []
    await refresh()
    if (missing.length > 0) {
      pendingReadiness.value = { documentId: result.data.id, missingVariables: missing }
    } else {
      pendingReadiness.value = null
      await link(result.data.id, 'sign')
    }
  } finally { busy.value = false }
}

async function completeMissing(payload: { overrides: ConsentOverridesPayload, saveToPatient: boolean }) {
  if (!pendingReadiness.value) return
  const documentId = pendingReadiness.value.documentId
  busy.value = true
  try {
    const res = await api.post<{ data: { id: string, missing_variables?: string[] } }>(
      `/api/v1/documents/consents/${documentId}/complete`,
      {
        overrides: payload.overrides,
        save_to_patient: payload.saveToPatient
      }
    )
    const remaining = res.data.missing_variables ?? []
    blanksWarning.value = remaining.length > 0
    pendingReadiness.value = null
    await refresh()
    await link(documentId, 'sign')
  } finally { busy.value = false }
}

async function skipMissing() {
  if (!pendingReadiness.value) return
  const documentId = pendingReadiness.value.documentId
  busy.value = true
  try {
    pendingReadiness.value = null
    blanksWarning.value = true
    await link(documentId, 'sign')
  } finally { busy.value = false }
}

async function link(id: string, purpose: 'sign' | 'revoke') {
  const result = await api.post<{ data: { url: string, qr_data_url: string } }>(`/api/v1/documents/consents/${id}/links?purpose=${purpose}`, {})
  signingUrl.value = result.data.url
  qrImage.value = result.data.qr_data_url
  pendingLink.value = { id, purpose }
  qrOpen.value = true
  message.value = t('documents.consent.linkHelp')
}
function startEditConsent(doc: ConsentDocument) {
  editingConsent.value = doc.id
  consentTitle.value = doc.title
  consentText.value = doc.content?.text || ''
}
async function saveConsent() {
  busy.value = true
  try {
    await api.patch(`/api/v1/documents/${editingConsent.value}`, {
      title: consentTitle.value, content: { text: consentText.value }
    })
    editingConsent.value = ''
    signingUrl.value = ''
    message.value = t('documents.consent.linksInvalidated')
    await refresh()
  } finally { busy.value = false }
}
async function archiveConsent(id: string) {
  busy.value = true
  try {
    await api.del(`/api/v1/documents/${id}`)
    signingUrl.value = ''
    editingConsent.value = ''
    if (pendingReadiness.value?.documentId === id) pendingReadiness.value = null
    message.value = t('documents.consent.linksInvalidated')
    await refresh()
  } finally { busy.value = false }
}
async function deleteConsent(doc: ConsentDocument) {
  if (!window.confirm(t('documents.consent.confirmDelete', { title: doc.title }))) return
  busy.value = true
  try {
    await api.del(`/api/v1/documents/consents/${doc.id}`, { errorToast: false })
    signingUrl.value = ''
    qrImage.value = ''
    if (editingConsent.value === doc.id) editingConsent.value = ''
    if (pendingReadiness.value?.documentId === doc.id) pendingReadiness.value = null
    message.value = t('documents.consent.deleted')
  } catch {
    message.value = t('documents.consent.deleteFailed')
  } finally {
    busy.value = false
  }
  await refresh()
}
async function generatePreview(id: string) {
  busy.value = true
  try {
    // Render the captions and draft watermark in the UI language, as the
    // documents page does (#524); without it the route falls back to es (#1041).
    await api.post(`/api/v1/documents/generate?locale=${encodeURIComponent(locale.value)}`, { document_id: id })
    await refresh()
  } finally { busy.value = false }
}
async function downloadPreview(id: string) {
  const response = await api.raw(`/api/v1/documents/${id}/download`)
  if (!response.ok) {
    message.value = t('documents.consent.noEvidence')
    return
  }
  const url = URL.createObjectURL(await response.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = 'consent-preview.pdf'
  a.click()
  URL.revokeObjectURL(url)
}
async function copyLink() {
  await navigator.clipboard.writeText(signingUrl.value)
  toast.add({ title: t('common.copied'), color: 'success' })
}
async function download(id: string, purpose: 'sign' | 'revoke') {
  const response = await api.raw(`/api/v1/documents/consents/${id}/evidence/${purpose}/download`)
  if (!response.ok) {
    message.value = t('documents.consent.noEvidence')
    return
  }
  const url = URL.createObjectURL(await response.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = `consent-${purpose}.pdf`
  a.click()
  URL.revokeObjectURL(url)
}
onMounted(() => refresh())
</script>

<template>
  <UCard :ui="{ body: 'space-y-3' }">
    <template #header>
      <h3 class="font-semibold">
        {{ t('documents.consent.title') }}
      </h3>
    </template>
    <div class="space-y-1">
      <label class="block text-sm font-medium">{{ t('documents.consent.template') }}</label>
      <USelect
        v-model="templateId"
        :items="templateOptions"
        :placeholder="t('documents.consent.selectTemplate')"
        class="w-full"
        data-testid="consent-template-select"
      />
    </div>
    <ConsentProfessionalSelect
      v-if="can(PERMISSIONS.generatedDocuments.write) && needsProfessional"
      v-model="professionalId"
      :patient-id="props.ctx.patient.id"
      :disabled="busy"
    />
    <div
      v-if="can(PERMISSIONS.generatedDocuments.write)"
      class="flex flex-wrap gap-2"
    >
      <UButton
        :disabled="!templateId || (needsProfessional && !professionalId) || busy"
        data-testid="consent-create-button"
        @click="create"
      >
        {{ t('documents.consent.create') }}
      </UButton>
    </div>
    <ConsentReadinessPanel
      v-if="pendingReadiness"
      :missing-variables="pendingReadiness.missingVariables"
      :can-write-patient="canWritePatient"
      :busy="busy"
      @complete="completeMissing"
      @skip="skipMissing"
      @cancel="pendingReadiness = null"
    />
    <p
      v-if="blanksWarning"
      class="text-xs text-warning font-medium"
      role="status"
      data-testid="consent-blanks-notice"
    >
      {{ t('documents.consent.continuedWithBlanks') }}
    </p>
    <NuxtLink
      v-if="can(PERMISSIONS.generatedDocuments.write)"
      to="/settings/clinical/consent-templates"
      class="inline-block text-sm text-primary hover:underline"
    >
      {{ t('documents.settings.consentTemplates.manageLink') }}
    </NuxtLink>
    <UModal
      v-model:open="qrOpen"
      :title="t('documents.consent.qrTitle')"
      :description="t('documents.consent.linkHelp')"
    >
      <template #body>
        <div class="flex flex-col items-center gap-3 p-4">
          <p
            v-if="blanksWarning"
            class="text-xs text-warning font-medium text-center"
            data-testid="consent-qr-blanks-notice"
          >
            {{ t('documents.consent.continuedWithBlanks') }}
          </p>
          <img
            v-if="qrImage"
            :src="qrImage"
            :alt="t('documents.consent.qrTitle')"
            class="h-48 w-48"
          >
          <UButton
            color="neutral"
            variant="ghost"
            icon="i-lucide-copy"
            @click="copyLink"
          >
            {{ t('documents.consent.copy') }}
          </UButton>
        </div>
      </template>
    </UModal>
    <p v-if="message && !qrOpen">
      {{ message }}
    </p>
    <ul class="space-y-3">
      <li
        v-for="doc in documents"
        :key="doc.id"
        class="border-t pt-2"
      >
        <p>
          {{ doc.title }} · {{ t(`documents.consent.status.${doc.status}`) }}
          <UBadge
            v-if="doc.revoked"
            color="warning"
          >
            {{ t('documents.consent.revoked') }}
          </UBadge>
        </p>
        <div
          v-if="editingConsent === doc.id"
          class="space-y-2 pt-2"
        >
          <label class="block">
            {{ t('documents.consent.consentTitle') }}
            <UInput
              v-model="consentTitle"
              class="w-full"
            />
          </label>
          <label class="block">
            {{ t('documents.consent.consentText') }}
            <UTextarea
              v-model="consentText"
              class="w-full"
              :rows="6"
            />
            <span class="block text-xs text-muted-foreground">{{ t('documents.consent.formatHelp') }}</span>
          </label>
          <p class="text-sm">
            {{ t('documents.consent.editInvalidates') }}
          </p>
          <UButton
            :disabled="busy || !consentTitle.trim() || !consentText.trim()"
            @click="saveConsent"
          >
            {{ t('common.save') }}
          </UButton>
          <UButton
            variant="ghost"
            @click="editingConsent = ''"
          >
            {{ t('common.cancel') }}
          </UButton>
        </div>
        <div class="flex flex-wrap gap-2">
          <template v-if="doc.status !== 'archived' && !doc.signed">
            <template v-if="can(PERMISSIONS.generatedDocuments.write)">
              <UButton
                size="xs"
                :disabled="busy"
                @click="link(doc.id, 'sign')"
              >
                {{ t('documents.consent.signLink') }}
              </UButton>
              <UButton
                size="xs"
                variant="outline"
                :disabled="busy"
                @click="startEditConsent(doc)"
              >
                {{ t('documents.consent.editConsent') }}
              </UButton>
              <UButton
                size="xs"
                variant="outline"
                :disabled="busy"
                @click="archiveConsent(doc.id)"
              >
                {{ t('documents.consent.archiveConsent') }}
              </UButton>
              <UButton
                v-if="doc.deletable"
                size="xs"
                color="error"
                variant="outline"
                :disabled="busy"
                @click="deleteConsent(doc)"
              >
                {{ t('documents.consent.deleteConsent') }}
              </UButton>
              <UButton
                size="xs"
                variant="outline"
                :disabled="busy"
                @click="generatePreview(doc.id)"
              >
                {{ t('documents.consent.generatePreview') }}
              </UButton>
            </template>
            <UButton
              v-if="doc.status === 'generated'"
              size="xs"
              @click="downloadPreview(doc.id)"
            >
              {{ t('documents.consent.downloadPreview') }}
            </UButton>
          </template>
          <template v-else-if="doc.status !== 'archived' && doc.signed && doc.evidenceAvailable">
            <UButton
              size="xs"
              @click="download(doc.id, 'sign')"
            >
              {{ t('documents.consent.download') }}
            </UButton>
            <UButton
              v-if="can(PERMISSIONS.generatedDocuments.write) && !doc.revoked"
              size="xs"
              variant="outline"
              @click="link(doc.id, 'revoke')"
            >
              {{ t('documents.consent.revoke') }}
            </UButton>
            <UButton
              v-if="doc.revoked"
              size="xs"
              variant="outline"
              @click="download(doc.id, 'revoke')"
            >
              {{ t('documents.consent.downloadRevocation') }}
            </UButton>
          </template>
          <UButton
            v-else-if="doc.status === 'archived' && doc.deletable && can(PERMISSIONS.generatedDocuments.write)"
            size="xs"
            color="error"
            variant="outline"
            :disabled="busy"
            @click="deleteConsent(doc)"
          >
            {{ t('documents.consent.deleteConsent') }}
          </UButton>
          <p v-else-if="!doc.evidenceAvailable">
            {{ t('documents.consent.evidenceUnavailable') }}
          </p>
        </div>
      </li>
    </ul>
  </UCard>
</template>
