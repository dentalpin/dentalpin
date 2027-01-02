<script setup lang="ts">
import type { ApiResponse } from '~~/app/types'
import { errorMessage } from '~~/app/utils/error'

interface TreatmentOption { id: string, label: string }
interface ConsentTemplate {
  id: string
  title: string
  body: string
  is_active?: boolean
  purpose?: string
  treatments?: { id: string, name: string }[]
  consents_count?: number
}
interface CatalogBrief { id: string, internal_code: string, names: Record<string, string> }

const { t } = useI18n()
const api = useApi()
const toast = useToast()

const templates = ref<ConsentTemplate[]>([])
const loading = ref(true)
const saving = ref(false)
const archivingId = ref('')
const editing = ref('')
const title = ref('')
const body = ref('')
const editorCard = ref<HTMLElement | null>(null)
const purpose = ref('treatment')
const PURPOSES = ['treatment', 'data_protection', 'whatsapp', 'commercial', 'review_reminders']
const purposeItems = computed(() => PURPOSES.map(value => ({ value, label: t(`documents.consents.templates.purposes.${value}`) })))
// Treatments that call for this template. Sent only when the list was touched.
const linkedTreatments = ref<TreatmentOption[]>([])
const treatmentsTouched = ref(false)
const treatmentSearch = ref('')
const treatmentOptions = ref<TreatmentOption[]>([])
const { can } = usePermissions()
const canLinkTreatments = computed(() => can('catalog.read'))
let treatmentTimer: ReturnType<typeof setTimeout> | null = null

function catalogLabel(item: CatalogBrief): string {
  return item.names?.es || Object.values(item.names || {})[0] || item.internal_code
}

watch(treatmentSearch, (value) => {
  if (treatmentTimer) clearTimeout(treatmentTimer)
  if (!canLinkTreatments.value || value.length < 2) return
  treatmentTimer = setTimeout(async () => {
    try {
      const res = await api.get<{ data: CatalogBrief[] }>(`/api/v1/catalog/items/search?q=${encodeURIComponent(value)}&limit=15`)
      treatmentOptions.value = res.data.map(item => ({ id: item.id, label: catalogLabel(item) }))
    } catch {
      treatmentOptions.value = []
    }
  }, 300)
})

function onTreatmentsChange(value: TreatmentOption[]) {
  linkedTreatments.value = value
  treatmentsTouched.value = true
}

// Keep in sync with VARIABLE_NAMES in backend consent_variables.py.
const TEMPLATE_VARIABLES = ['patient_name', 'patient_id_document', 'patient_birth_date', 'patient_phone', 'clinic_name', 'professional_name', 'professional_license', 'treatment_teeth', 'date']
const variableList = TEMPLATE_VARIABLES.map(name => `{{ ${name} }}`).join(', ')

// A consent the clinic collects as data controller has no practitioner, so these stay blank.
const practitionerVarsWarning = computed(() =>
  purpose.value !== 'treatment' && /\{\{\s*professional_(name|license)\s*\}\}/.test(body.value)
)

async function move(index: number, delta: -1 | 1): Promise<void> {
  const target = index + delta
  if (target < 0 || target >= templates.value.length) return
  const ids = templates.value.map(item => item.id)
  ;[ids[index], ids[target]] = [ids[target]!, ids[index]!]
  saving.value = true
  try {
    await api.put('/api/v1/documents/consent-templates/order', { ids })
    await fetchTemplates()
  } catch (error: unknown) {
    toast.add({ title: errorMessage(error, t('common.error')), color: 'error' })
  } finally {
    saving.value = false
  }
}

const canSave = computed(() => !!title.value.trim() && !!body.value.trim() && !saving.value)

async function fetchTemplates(): Promise<void> {
  loading.value = true
  try {
    const res = await api.get<ApiResponse<ConsentTemplate[]>>('/api/v1/documents/consent-templates?include_archived=true')
    templates.value = res.data
  } catch (error: unknown) {
    toast.add({ title: errorMessage(error, t('common.error')), color: 'error' })
  } finally {
    loading.value = false
  }
}

function reset(): void {
  editing.value = ''
  title.value = ''
  body.value = ''
  purpose.value = 'treatment'
  linkedTreatments.value = []
  treatmentsTouched.value = false
  treatmentSearch.value = ''
}

async function edit(template: ConsentTemplate): Promise<void> {
  editing.value = template.id
  title.value = template.title
  body.value = template.body
  purpose.value = template.purpose || 'treatment'
  linkedTreatments.value = (template.treatments || []).map(x => ({ id: x.id, label: x.name }))
  treatmentsTouched.value = false
  // The editor sits below the list: bring it into view so the click visibly does something.
  await nextTick()
  editorCard.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  editorCard.value?.querySelector('textarea')?.focus({ preventScroll: true })
}

async function save(): Promise<void> {
  saving.value = true
  try {
    const payload = { title: title.value.trim(), body: body.value.trim(), purpose: purpose.value }
    let id = editing.value
    if (id) await api.put(`/api/v1/documents/consent-templates/${id}`, payload)
    else id = (await api.post<ApiResponse<{ id: string }>>('/api/v1/documents/consent-templates', payload)).data.id
    if (treatmentsTouched.value && canLinkTreatments.value) {
      await api.put(`/api/v1/documents/consent-templates/${id}/treatments`, {
        catalog_item_ids: linkedTreatments.value.map(x => x.id)
      })
    }
    toast.add({ title: t('documents.settings.consentTemplates.saved'), color: 'success' })
    reset()
    await fetchTemplates()
  } catch (error: unknown) {
    toast.add({ title: errorMessage(error, t('common.error')), color: 'error' })
  } finally {
    saving.value = false
  }
}

async function setArchived(template: ConsentTemplate, archived: boolean): Promise<void> {
  archivingId.value = template.id
  try {
    await api.post(`/api/v1/documents/consent-templates/${template.id}/${archived ? 'archive' : 'unarchive'}`, {})
    toast.add({
      title: t(archived ? 'documents.settings.consentTemplateArchive.archivedToast' : 'documents.settings.consentTemplateArchive.restoredToast'),
      color: 'success'
    })
    await fetchTemplates()
  } catch (error: unknown) {
    toast.add({ title: errorMessage(error, t('common.error')), color: 'error' })
  } finally {
    archivingId.value = ''
  }
}

onMounted(fetchTemplates)
</script>

<template>
  <div class="space-y-4">
    <UCard :loading="loading">
      <p class="text-sm text-muted-foreground">
        {{ t('documents.settings.consentTemplates.help') }}
        {{ t('documents.settings.consentTemplateArchive.help') }}
      </p>
      <p
        v-if="!loading && !templates.length"
        class="pt-3 text-sm"
      >
        {{ t('documents.settings.consentTemplates.empty') }}
      </p>
      <ul
        v-else
        class="divide-y divide-[var(--color-border-subtle)]"
      >
        <li
          v-for="(template, index) in templates"
          :key="template.id"
          class="flex items-start justify-between gap-3 py-3"
        >
          <div
            class="min-w-0"
            :class="template.is_active === false && 'opacity-60'"
          >
            <p class="flex items-center gap-2 font-medium">
              {{ template.title }}
              <UBadge
                v-if="template.is_active === false"
                color="neutral"
                variant="subtle"
                size="sm"
              >
                {{ t('documents.settings.consentTemplateArchive.archived') }}
              </UBadge>
            </p>
            <p class="line-clamp-2 text-sm text-muted-foreground">
              {{ template.body }}
            </p>
            <p
              class="text-xs text-muted-foreground"
              data-testid="template-links-summary"
            >
              <template v-if="template.treatments?.length">
                {{ template.treatments.map(x => x.name).join(', ') }}
              </template>
              <template v-else>
                {{ t('documents.consents.templates.noTreatments') }}
              </template>
              · {{ t(`documents.consents.templates.purposes.${template.purpose || 'treatment'}`) }}
              · {{ t('documents.consents.templates.consentsCount', { count: template.consents_count || 0 }) }}
            </p>
          </div>
          <div class="flex shrink-0 gap-2">
            <UButton
              size="xs"
              variant="ghost"
              color="neutral"
              icon="i-lucide-arrow-up"
              :aria-label="t('documents.consents.templates.moveUp')"
              :disabled="saving || index === 0"
              data-testid="template-move-up"
              @click="move(index, -1)"
            />
            <UButton
              size="xs"
              variant="ghost"
              color="neutral"
              icon="i-lucide-arrow-down"
              :aria-label="t('documents.consents.templates.moveDown')"
              :disabled="saving || index === templates.length - 1"
              data-testid="template-move-down"
              @click="move(index, 1)"
            />
            <UButton
              size="xs"
              variant="outline"
              icon="i-lucide-pencil"
              data-testid="template-edit"
              :disabled="saving"
              @click="edit(template)"
            >
              {{ t('documents.consent.editTemplate') }}
            </UButton>
            <UButton
              size="xs"
              variant="outline"
              color="neutral"
              :icon="template.is_active === false ? 'i-lucide-archive-restore' : 'i-lucide-archive'"
              :loading="archivingId === template.id"
              :disabled="saving || !!archivingId"
              @click="setArchived(template, template.is_active !== false)"
            >
              {{ t(template.is_active === false ? 'documents.settings.consentTemplateArchive.restore' : 'documents.settings.consentTemplateArchive.archive') }}
            </UButton>
          </div>
        </li>
      </ul>
    </UCard>

    <div ref="editorCard">
      <UCard>
        <template #header>
          <h3 class="font-semibold">
            {{ t('documents.consent.manageTemplate') }}
          </h3>
        </template>
        <div class="space-y-4">
          <UFormField :label="t('documents.consent.templateTitle')">
            <UInput
              v-model="title"
              class="w-full"
              :maxlength="200"
            />
          </UFormField>
          <UFormField :label="t('documents.consents.templates.purpose')">
            <USelect
              v-model="purpose"
              :items="purposeItems"
              class="w-full sm:w-72"
              data-testid="template-purpose"
            />
          </UFormField>
          <UAlert
            v-if="practitionerVarsWarning"
            color="warning"
            variant="subtle"
            icon="i-lucide-triangle-alert"
            :description="t('documents.consents.templates.practitionerVarsWarning')"
            data-testid="template-practitioner-warning"
          />
          <UFormField
            v-if="canLinkTreatments && purpose === 'treatment'"
            :label="t('documents.consents.templates.treatments')"
            :description="t('documents.consents.templates.treatmentsHelp')"
          >
            <UInputMenu
              v-model:search-term="treatmentSearch"
              :model-value="linkedTreatments"
              :items="treatmentOptions"
              multiple
              ignore-filter
              icon="i-lucide-search"
              class="w-full"
              :placeholder="t('documents.consents.templates.treatmentsSearch')"
              data-testid="template-treatments"
              @update:model-value="onTreatmentsChange"
            />
          </UFormField>
          <UFormField :label="t('documents.consent.templateText')">
            <UTextarea
              v-model="body"
              class="w-full"
              :rows="10"
            />
            <template #help>
              {{ t('documents.consent.formatHelp') }}
              <span data-testid="consent-variables-help">{{ t('documents.consent.variablesHelp', { variables: variableList }) }}</span>
            </template>
          </UFormField>
        </div>
        <template #footer>
          <div class="flex justify-end gap-2">
            <UButton
              v-if="editing"
              variant="ghost"
              @click="reset"
            >
              {{ t('common.cancel') }}
            </UButton>
            <UButton
              color="primary"
              :disabled="!canSave"
              :loading="saving"
              @click="save"
            >
              {{ t('documents.consent.saveTemplate') }}
            </UButton>
          </div>
        </template>
      </UCard>
    </div>
  </div>
</template>
