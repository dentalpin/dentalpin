<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import type { ApiResponse, PaginatedResponse, Patient } from '~~/app/types'
import ConsentLinkDialog from '../../components/consents/ConsentLinkDialog.vue'
import ConsentPreview, { type ConsentPreviewStrip } from '../../components/consents/ConsentPreview.vue'
import ConsentProfessionalSelect from '../../components/consent/ConsentProfessionalSelect.vue'
import ConsentReadinessPanel, { type ConsentOverridesPayload } from '../../components/consent/ConsentReadinessPanel.vue'

// Prepare a consent in three steps: who and what, review the document, sign.
// Optional query: patient, template, appointment, professional, treatment (the
// inbox "Missing" rows open the wizard with these already set).
interface TemplateOption {
  id: string
  title: string
  purpose: string
  treatments: { id: string, name: string }[]
}
interface Option { id: string, label: string }
interface PreviewData {
  id: string
  title: string
  body_html: string
  blank_count: number
  missing_variables: string[]
  strip: ConsentPreviewStrip
  is_minor: boolean
}

const route = useRoute()
const { t } = useI18n()
const { can } = usePermissions()
const api = useApi()
const toast = useToast()

const canWrite = computed(() => can(PERMISSIONS.generatedDocuments.write))
const canWritePatient = computed(() => can(PERMISSIONS.patients.write))
const canSearchCatalog = computed(() => can(PERMISSIONS.catalog.read))

function queryValue(name: string): string | null {
  const value = route.query[name]
  return typeof value === 'string' && value ? value : null
}

const step = ref<1 | 2 | 3>(1)
const busy = ref(false)

// --- step 1 -------------------------------------------------------------
const selectedPatient = ref<Option | undefined>(undefined)
const patientSearch = ref('')
const patientOptions = ref<Option[]>([])
const searchingPatients = ref(false)
let patientTimer: ReturnType<typeof setTimeout> | null = null

watch(patientSearch, (value) => {
  if (patientTimer) clearTimeout(patientTimer)
  if (value.length < 2) {
    patientOptions.value = []
    return
  }
  patientTimer = setTimeout(async () => {
    searchingPatients.value = true
    try {
      const params = new URLSearchParams({ search: value, page: '1', page_size: '10' })
      const res = await api.get<PaginatedResponse<Patient>>(`/api/v1/patients?${params.toString()}`)
      patientOptions.value = res.data.map(p => ({ id: p.id, label: `${p.last_name}, ${p.first_name}` }))
    } catch {
      patientOptions.value = []
    } finally {
      searchingPatients.value = false
    }
  }, 300)
})

const templates = ref<TemplateOption[]>([])
const templateId = ref<string | null>(queryValue('template'))
// USelect models are string | undefined; the wizard keeps null for "nothing chosen".
const templateModel = computed<string | undefined>({
  get: () => templateId.value ?? undefined,
  set: (value) => {
    templateId.value = value ?? null
  }
})
const professionalId = ref<string | null>(queryValue('professional'))
const presetProfessionalId = queryValue('professional')
const treatmentOption = ref<Option | undefined>(undefined)
const treatmentSearch = ref('')
const treatmentOptions = ref<Option[]>([])
let treatmentTimer: ReturnType<typeof setTimeout> | null = null

interface CatalogBrief { id: string, internal_code: string, names: Record<string, string> }
function catalogLabel(item: CatalogBrief): string {
  return item.names?.es || Object.values(item.names || {})[0] || item.internal_code
}

watch(treatmentSearch, (value) => {
  if (treatmentTimer) clearTimeout(treatmentTimer)
  if (!canSearchCatalog.value || value.length < 2) return
  treatmentTimer = setTimeout(async () => {
    try {
      const res = await api.get<{ data: CatalogBrief[] }>(`/api/v1/catalog/items/search?q=${encodeURIComponent(value)}&limit=10`)
      treatmentOptions.value = res.data.map(item => ({ id: item.id, label: catalogLabel(item) }))
    } catch {
      treatmentOptions.value = []
    }
  }, 300)
})

const suggestedTemplateIds = computed(() => {
  const id = treatmentOption.value?.id
  if (!id) return new Set<string>()
  return new Set(templates.value.filter(tpl => tpl.treatments.some(x => x.id === id)).map(tpl => tpl.id))
})
// Consents about a treatment name a practitioner; the ones the clinic collects as
// data controller (WhatsApp, data protection…) do not.
const needsProfessional = computed(() => {
  const tpl = templates.value.find(item => item.id === templateId.value)
  return !tpl || tpl.purpose === 'treatment'
})
const templateItems = computed(() =>
  [...templates.value]
    .sort((a, b) => Number(suggestedTemplateIds.value.has(b.id)) - Number(suggestedTemplateIds.value.has(a.id)))
    .map(tpl => ({
      label: suggestedTemplateIds.value.has(tpl.id) ? `${tpl.title} · ${t('documents.consents.wizard.suggested')}` : tpl.title,
      value: tpl.id
    }))
)
// A treatment with exactly the right template picks it, unless one was chosen already.
watch(treatmentOption, () => {
  const first = templates.value.find(tpl => suggestedTemplateIds.value.has(tpl.id))
  if (first && (!templateId.value || !suggestedTemplateIds.value.has(templateId.value))) templateId.value = first.id
})

const step1Valid = computed(() =>
  canWrite.value && !!selectedPatient.value?.id && !!templateId.value
  && (!needsProfessional.value || !!professionalId.value)
)

// --- step 2 -------------------------------------------------------------
const draft = ref<{ id: string, key: string } | null>(null)
const preview = ref<PreviewData | null>(null)
const initialMissing = ref<string[]>([])
const readinessPanel = ref<InstanceType<typeof ConsentReadinessPanel> | null>(null)

function draftKey(): string {
  return `${selectedPatient.value?.id}|${templateId.value}|${needsProfessional.value ? professionalId.value : ''}`
}

async function loadPreview() {
  if (!draft.value) return
  const res = await api.get<ApiResponse<PreviewData>>(`/api/v1/documents/consents/${draft.value.id}/preview`)
  preview.value = res.data
}

async function dropDraft() {
  if (!draft.value) return
  const id = draft.value.id
  draft.value = null
  preview.value = null
  try {
    await api.del(`/api/v1/documents/consents/${id}`, { errorToast: false })
  } catch {
    // A leftover draft shows up under "Pending" and can be deleted from there.
  }
}

async function toReview() {
  if (!step1Valid.value) return
  busy.value = true
  try {
    if (!draft.value || draft.value.key !== draftKey()) {
      await dropDraft()
      const created = await api.post<ApiResponse<{ id: string, missing_variables?: string[] }>>(
        '/api/v1/documents/consents',
        {
          patient_id: selectedPatient.value!.id,
          template_id: templateId.value,
          professional_id: needsProfessional.value ? professionalId.value : undefined
        },
        { errorToast: false }
      )
      draft.value = { id: created.data.id, key: draftKey() }
      initialMissing.value = created.data.missing_variables ?? []
    }
    await loadPreview()
    step.value = 2
  } catch {
    toast.add({ title: t('documents.consents.wizard.createFailed'), color: 'error' })
  } finally {
    busy.value = false
  }
}

// Each datum updates the draft preview on blur (never writing to the patient
// record until the user explicitly continues to the signing step).
async function commitData(payload: { overrides: ConsentOverridesPayload, saveToPatient: boolean }): Promise<boolean> {
  if (!draft.value) return false
  busy.value = true
  try {
    await api.post(
      `/api/v1/documents/consents/${draft.value.id}/complete`,
      { overrides: payload.overrides, save_to_patient: payload.saveToPatient },
      { errorToast: false }
    )
    await loadPreview()
    return true
  } catch {
    toast.add({ title: t('documents.consents.wizard.completeFailed'), color: 'error' })
    return false
  } finally {
    busy.value = false
  }
}

const missingNow = computed(() => preview.value?.missing_variables ?? [])

async function toSign() {
  const pending = readinessPanel.value?.payload()
  if (pending && Object.keys(pending.overrides).length > 0) {
    const ok = await commitData(pending)
    if (!ok) return
  }
  if (missingNow.value.length > 0) {
    toast.add({ title: t('documents.consent.continuedWithBlanks'), color: 'warning' })
  }
  step.value = 3
}

// --- step 3 -------------------------------------------------------------
const linkOpen = ref(false)
const linkUrl = ref('')
const linkQr = ref('')

async function newLink() {
  if (!draft.value) return null
  const res = await api.post<{ data: { url: string, qr_data_url: string } }>(
    `/api/v1/documents/consents/${draft.value.id}/links?purpose=sign`, {}
  )
  return res.data
}

async function signOnTablet() {
  busy.value = true
  try {
    const link = await newLink()
    // Same tab: the clinic tablet goes straight to the page the patient signs on.
    if (link) await navigateTo(link.url, { external: true })
  } finally { busy.value = false }
}

async function signWithQr() {
  busy.value = true
  try {
    const link = await newLink()
    if (!link) return
    linkUrl.value = link.url
    linkQr.value = link.qr_data_url
    linkOpen.value = true
  } finally { busy.value = false }
}

const stepLabels = computed(() => [
  t('documents.consents.wizard.step1'),
  t('documents.consents.wizard.step2'),
  t('documents.consents.wizard.step3')
])

onMounted(async () => {
  try {
    const res = await api.get<{ data: TemplateOption[] }>('/api/v1/documents/consent-templates')
    templates.value = res.data
    const first = queryValue('treatment')
    if (first && canSearchCatalog.value) {
      const item = await api.get<{ data: CatalogBrief }>(`/api/v1/catalog/items/${first}`, { errorToast: false })
      treatmentOption.value = { id: item.data.id, label: catalogLabel(item.data) }
    }
    const patientId = queryValue('patient')
    if (patientId) {
      const res2 = await api.get<ApiResponse<Patient>>(`/api/v1/patients/${patientId}`)
      selectedPatient.value = { id: res2.data.id, label: `${res2.data.last_name}, ${res2.data.first_name}` }
    }
  } catch {
    // The form still works: the user picks everything by hand.
  }
})
</script>

<template>
  <div class="mx-auto max-w-5xl space-y-6">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="text-2xl font-bold">
        {{ t('documents.consents.new') }}
      </h1>
      <UButton
        variant="ghost"
        to="/consents"
        data-testid="wizard-cancel"
      >
        {{ t('common.cancel') }}
      </UButton>
    </div>

    <ol
      class="flex flex-wrap gap-2 text-sm"
      data-testid="wizard-steps"
    >
      <li
        v-for="(label, index) in stepLabels"
        :key="label"
        class="rounded-full border px-3 py-1"
        :class="step === index + 1 ? 'border-primary bg-primary/10 font-semibold text-primary' : 'border-default text-muted-foreground'"
        :aria-current="step === index + 1 ? 'step' : undefined"
      >
        {{ index + 1 }}. {{ label }}
      </li>
    </ol>

    <!-- Step 1 -->
    <section
      v-if="step === 1"
      class="space-y-4"
      data-testid="wizard-step-1"
    >
      <UFormField
        :label="t('documents.consents.wizard.patient')"
        required
      >
        <UInputMenu
          v-model="selectedPatient"
          v-model:search-term="patientSearch"
          :items="patientOptions"
          :loading="searchingPatients"
          ignore-filter
          icon="i-lucide-search"
          class="w-full"
          :placeholder="t('documents.selectPatient')"
          data-testid="wizard-patient"
        />
      </UFormField>
      <UFormField
        v-if="canSearchCatalog"
        :label="t('documents.consents.wizard.treatment')"
        :description="t('documents.consents.wizard.treatmentHelp')"
      >
        <UInputMenu
          v-model="treatmentOption"
          v-model:search-term="treatmentSearch"
          :items="treatmentOptions"
          ignore-filter
          icon="i-lucide-search"
          class="w-full"
          data-testid="wizard-treatment"
        />
      </UFormField>
      <UFormField
        :label="t('documents.consents.wizard.template')"
        required
      >
        <USelect
          v-model="templateModel"
          :items="templateItems"
          class="w-full"
          :placeholder="t('documents.consent.selectTemplate')"
          data-testid="wizard-template"
        />
      </UFormField>
      <ConsentProfessionalSelect
        v-if="selectedPatient && needsProfessional"
        v-model="professionalId"
        :patient-id="selectedPatient.id"
        :preset-id="presetProfessionalId"
      />
      <div class="flex justify-end">
        <UButton
          :disabled="!step1Valid || busy"
          :loading="busy"
          trailing-icon="i-lucide-arrow-right"
          data-testid="wizard-next-1"
          @click="toReview"
        >
          {{ t('documents.consents.wizard.next') }}
        </UButton>
      </div>
    </section>

    <!-- Step 2 -->
    <section
      v-else-if="step === 2 && preview"
      class="space-y-4"
      data-testid="wizard-step-2"
    >
      <p
        v-if="preview.is_minor"
        class="rounded-md bg-warning/10 p-3 text-sm text-warning"
        data-testid="wizard-minor-note"
      >
        {{ t('documents.consents.wizard.minorNote') }}
      </p>
      <div class="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <ConsentPreview
          :title="preview.title"
          :body-html="preview.body_html"
          :strip="preview.strip"
        />
        <aside class="space-y-3">
          <ConsentReadinessPanel
            v-if="initialMissing.length > 0"
            ref="readinessPanel"
            :missing-variables="missingNow"
            :all-variables="initialMissing"
            :can-write-patient="canWritePatient"
            :busy="busy"
            hide-actions
            @commit="commitData"
          />
          <p
            v-else
            class="rounded-md bg-success/10 p-3 text-sm text-success"
            data-testid="wizard-all-ready"
          >
            {{ t('documents.consents.wizard.allReady') }}
          </p>
          <p
            v-if="preview.blank_count > 0"
            class="text-xs text-muted-foreground"
          >
            {{ t('documents.consents.wizard.blankLegend') }}
          </p>
        </aside>
      </div>
      <div class="flex justify-between">
        <UButton
          variant="outline"
          icon="i-lucide-arrow-left"
          data-testid="wizard-back-2"
          @click="step = 1"
        >
          {{ t('documents.consents.wizard.back') }}
        </UButton>
        <UButton
          :color="missingNow.length > 0 ? 'warning' : 'primary'"
          :disabled="busy"
          trailing-icon="i-lucide-arrow-right"
          data-testid="wizard-next-2"
          @click="toSign"
        >
          {{ missingNow.length > 0 ? t('documents.consent.continueWithoutCompleting') : t('documents.consents.wizard.next') }}
        </UButton>
      </div>
    </section>

    <!-- Step 3 -->
    <section
      v-else-if="step === 3"
      class="space-y-4"
      data-testid="wizard-step-3"
    >
      <div class="grid gap-3 md:grid-cols-3">
        <button
          type="button"
          class="rounded-lg border border-default p-4 text-left hover:bg-elevated/50 disabled:opacity-60"
          :disabled="busy"
          data-testid="wizard-sign-tablet"
          @click="signOnTablet"
        >
          <UIcon
            name="i-lucide-tablet"
            class="mb-2 h-6 w-6 text-primary"
          />
          <span class="block font-semibold">{{ t('documents.consents.wizard.onTablet') }}</span>
          <span class="block text-sm text-muted-foreground">{{ t('documents.consents.wizard.onTabletHelp') }}</span>
        </button>
        <button
          type="button"
          class="rounded-lg border border-default p-4 text-left hover:bg-elevated/50 disabled:opacity-60"
          :disabled="busy"
          data-testid="wizard-sign-qr"
          @click="signWithQr"
        >
          <UIcon
            name="i-lucide-qr-code"
            class="mb-2 h-6 w-6 text-primary"
          />
          <span class="block font-semibold">{{ t('documents.consents.wizard.viaQr') }}</span>
          <span class="block text-sm text-muted-foreground">{{ t('documents.consents.wizard.viaQrHelp') }}</span>
        </button>
        <div
          class="cursor-not-allowed rounded-lg border border-dashed border-default p-4 opacity-60"
          aria-disabled="true"
          data-testid="wizard-sign-paper"
        >
          <UIcon
            name="i-lucide-file-pen"
            class="mb-2 h-6 w-6"
          />
          <span class="block font-semibold">{{ t('documents.consents.wizard.onPaper') }}</span>
          <UBadge
            variant="subtle"
            color="neutral"
          >
            {{ t('documents.consents.wizard.soon') }}
          </UBadge>
        </div>
      </div>
      <div class="flex justify-between">
        <UButton
          variant="outline"
          icon="i-lucide-arrow-left"
          data-testid="wizard-back-3"
          @click="step = 2"
        >
          {{ t('documents.consents.wizard.back') }}
        </UButton>
        <UButton
          to="/consents"
          data-testid="wizard-back-to-inbox"
        >
          {{ t('documents.consents.wizard.backToInbox') }}
        </UButton>
      </div>
    </section>

    <ConsentLinkDialog
      v-model:open="linkOpen"
      :url="linkUrl"
      :qr="linkQr"
    />
  </div>
</template>
