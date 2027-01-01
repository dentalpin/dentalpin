<template>
  <UModal
    :open="open"
    :title="isEditing ? t('documents.editDocument') : t('documents.newDocument')"
    :ui="isPatientReportType ? { content: 'sm:max-w-5xl' } : undefined"
    @update:open="$emit('update:open', $event)"
  >
    <template #body>
      <div
        :class="isPatientReportType ? 'grid grid-cols-1 lg:grid-cols-12 gap-6' : 'space-y-4'"
      >
        <!-- Left column: form -->
        <div :class="isPatientReportType ? 'lg:col-span-5 space-y-4' : 'space-y-4'">
          <!-- Patient selector — server-side search, UInputMenu pattern (#208) -->
          <UFormField
            :label="t('documents.patient')"
            :hint="isPatientReportType ? t('documents.patientReports.fromRecord') : undefined"
            required
          >
            <UInputMenu
              v-model="selectedPatient"
              v-model:search-term="searchTerm"
              :class="fieldClass"
              :items="patientOptions"
              :loading="isSearching"
              ignore-filter
              icon="i-lucide-search"
              :placeholder="t('documents.selectPatient')"
            />
            <p
              v-if="searchResultsEmpty"
              class="text-sm text-muted-foreground"
            >
              {{ t('documents.patientSearchEmpty') }}
            </p>
          </UFormField>

          <!-- Document type -->
          <UFormField
            :label="t('documents.type')"
            required
          >
            <USelect
              v-model="form.document_type"
              :class="fieldClass"
              :items="documentTypeOptions"
              :placeholder="t('documents.selectType')"
              :disabled="isEditing || isAttendanceOnly"
            />
          </UFormField>

          <!-- Title -->
          <UFormField
            :label="t('documents.titleLabel')"
            required
          >
            <UInput
              v-model="form.title"
              :class="fieldClass"
              :placeholder="t('documents.titlePlaceholder')"
            />
          </UFormField>

          <!-- Prescription content -->
          <template v-if="form.document_type === 'prescription'">
            <UFormField :label="t('documents.content.diagnosis')">
              <UInput
                v-model="form.content.diagnosis"
                :class="fieldClass"
                :placeholder="t('documents.content.diagnosisPlaceholder')"
              />
            </UFormField>

            <div class="space-y-2">
              <div class="flex items-center justify-between">
                <label class="text-sm font-medium">{{ t('documents.content.medications') }}</label>
                <UButton
                  size="sm"
                  variant="ghost"
                  icon="i-lucide-plus"
                  @click="addMedication"
                >
                  {{ t('documents.content.addMedication') }}
                </UButton>
              </div>
              <div
                v-for="(med, idx) in form.content.medications"
                :key="idx"
                class="grid grid-cols-2 gap-2 p-2 border rounded"
              >
                <UInput
                  v-model="med.name"
                  :class="fieldClass"
                  :placeholder="t('documents.content.medName')"
                />
                <UInput
                  v-model="med.dose"
                  :class="fieldClass"
                  :placeholder="t('documents.content.medDose')"
                />
                <UInput
                  v-model="med.frequency"
                  :class="fieldClass"
                  :placeholder="t('documents.content.medFrequency')"
                />
                <UInput
                  v-model="med.duration"
                  :class="fieldClass"
                  :placeholder="t('documents.content.medDuration')"
                />
              </div>
            </div>

            <UFormField :label="t('documents.content.notes')">
              <UInput
                v-model="form.content.notes"
                :class="fieldClass"
                :placeholder="t('documents.content.notesPlaceholder')"
              />
            </UFormField>
          </template>

          <!-- Medical certificate content -->
          <template v-if="form.document_type === 'medical_certificate'">
            <UFormField :label="t('documents.content.diagnosis')">
              <UInput
                v-model="form.content.diagnosis"
                :class="fieldClass"
              />
            </UFormField>
            <UFormField :label="t('documents.content.description')">
              <UInput
                v-model="form.content.description"
                :class="fieldClass"
              />
            </UFormField>
            <UFormField :label="t('documents.content.recommendations')">
              <UInput
                v-model="form.content.recommendations"
                :class="fieldClass"
              />
            </UFormField>
            <!-- The period the certificate covers, printed on the PDF (#1411) -->
            <div class="grid grid-cols-2 gap-2">
              <UFormField :label="t('documents.content.validFrom')">
                <UInput
                  v-model="form.content.valid_from"
                  :class="fieldClass"
                  type="date"
                />
              </UFormField>
              <UFormField :label="t('documents.content.validUntil')">
                <UInput
                  v-model="form.content.valid_until"
                  :class="fieldClass"
                  type="date"
                />
              </UFormField>
            </div>
          </template>

          <!-- Referral content -->
          <template v-if="form.document_type === 'referral'">
            <UFormField :label="t('documents.content.referredTo')">
              <UInput
                v-model="form.content.referred_to"
                :class="fieldClass"
              />
            </UFormField>
            <UFormField :label="t('documents.content.specialty')">
              <UInput
                v-model="form.content.specialty"
                :class="fieldClass"
              />
            </UFormField>
            <UFormField :label="t('documents.content.reason')">
              <UInput
                v-model="form.content.reason"
                :class="fieldClass"
              />
            </UFormField>
            <UFormField :label="t('documents.content.clinicalSummary')">
              <UInput
                v-model="form.content.clinical_summary"
                :class="fieldClass"
              />
            </UFormField>
          </template>

          <!-- Radiology request content -->
          <template v-if="form.document_type === 'radiology_request'">
            <UFormField :label="t('documents.content.examType')">
              <UInput
                v-model="form.content.exam_type"
                :class="fieldClass"
              />
            </UFormField>
            <UFormField :label="t('documents.content.region')">
              <UInput
                v-model="form.content.region"
                :class="fieldClass"
              />
            </UFormField>
            <UFormField :label="t('documents.content.clinicalQuestion')">
              <UInput
                v-model="form.content.clinical_question"
                :class="fieldClass"
              />
            </UFormField>
          </template>

          <!-- Shared addressee for the three patient report types -->
          <template v-if="isPatientReportType">
            <UFormField :label="t('documents.patientReports.addressee')">
              <USelect
                v-model="addresseePreset"
                :class="fieldClass"
                :items="addresseeOptions"
              />
              <UInput
                v-if="addresseePreset === '__other__'"
                v-model="form.content.addressee"
                :class="fieldClass"
                class="mt-2"
                :placeholder="t('documents.patientReports.addresseeCustomPlaceholder')"
              />
            </UFormField>
          </template>

          <!-- Type 1: Treatment need report -->
          <template v-if="form.document_type === 'treatment_report'">
            <UFormField
              :label="t('documents.patientReports.treatment')"
              :hint="t('documents.patientReports.fromPlan')"
            >
              <USelect
                v-if="plannedTreatmentChoices.length > 0"
                v-model="selectedPlannedChoice"
                :class="fieldClass"
                :items="plannedTreatmentChoices"
                class="mb-2"
              />
              <UInput
                v-model="form.content.treatment"
                :class="fieldClass"
                :placeholder="t('documents.patientReports.treatmentPlaceholder')"
              />
            </UFormField>

            <UFormField
              :label="t('documents.patientReports.tooth')"
              :hint="t('documents.patientReports.fromPlannedTooth')"
            >
              <UInput
                v-model="form.content.tooth"
                :class="fieldClass"
                :placeholder="t('documents.patientReports.toothPlaceholder')"
              />
            </UFormField>

            <UFormField
              :label="t('documents.patientReports.reason')"
              :hint="t('documents.patientReports.confirmedByDoctor')"
            >
              <USelect
                v-model="reasonPreset"
                :class="fieldClass"
                :items="reasonOptions"
              />
              <UTextarea
                v-if="reasonPreset === '__other__'"
                v-model="form.content.reason"
                :class="fieldClass"
                class="mt-2"
                :rows="2"
                :placeholder="t('documents.patientReports.reasonCustomPlaceholder')"
              />
            </UFormField>

            <UFormField
              :label="t('documents.patientReports.clinicalContext')"
              :hint="t('documents.patientReports.fromOrtho')"
            >
              <label class="flex items-center gap-2 text-sm cursor-pointer">
                <input
                  v-model="form.content.in_orthodontics"
                  type="checkbox"
                  class="rounded border-default"
                >
                <span>{{ t('documents.patientReports.inOrthodontics') }}</span>
              </label>
            </UFormField>
          </template>

          <!-- Type 2: Completed treatments summary -->
          <template v-if="form.document_type === 'treatment_summary'">
            <div class="space-y-2">
              <div class="flex items-center justify-between">
                <label class="text-sm font-medium">
                  {{ t('documents.patientReports.performedTreatments') }}
                </label>
                <UButton
                  size="xs"
                  variant="ghost"
                  icon="i-lucide-plus"
                  @click="addSummaryItem"
                >
                  {{ t('documents.patientReports.addTreatmentLine') }}
                </UButton>
              </div>
              <p
                v-if="form.content.items.length === 0"
                class="text-xs text-muted-foreground"
              >
                {{ t('documents.patientReports.noPerformedTreatments') }}
              </p>
              <div
                v-for="(item, idx) in form.content.items"
                :key="idx"
                class="grid grid-cols-12 gap-1.5 items-center p-2 border border-default rounded-md"
              >
                <UInput
                  v-model="item.date"
                  :class="fieldClass"
                  type="date"
                  size="sm"
                  class="col-span-4"
                  :aria-label="t('documents.patientReports.lineDate')"
                />
                <UInput
                  v-model="item.treatment"
                  :class="fieldClass"
                  size="sm"
                  class="col-span-5"
                  :placeholder="t('documents.patientReports.lineTreatment')"
                />
                <UInput
                  v-model="item.tooth"
                  :class="fieldClass"
                  size="sm"
                  class="col-span-2"
                  :placeholder="t('documents.patientReports.lineTooth')"
                />
                <UButton
                  size="xs"
                  variant="ghost"
                  color="error"
                  icon="i-lucide-x"
                  class="col-span-1 justify-center"
                  :aria-label="t('documents.patientReports.removeTreatmentLine')"
                  @click="removeSummaryItem(idx)"
                />
              </div>
            </div>
          </template>

          <!-- Type 3: Attendance certificate -->
          <template v-if="form.document_type === 'attendance_certificate'">
            <UFormField
              v-if="appointmentOptions.length > 0"
              :label="t('documents.patientReports.appointment')"
              :hint="t('documents.patientReports.fromAgenda')"
            >
              <USelect
                v-model="selectedAppointmentId"
                :class="fieldClass"
                :items="appointmentOptions"
              />
            </UFormField>

            <UFormField
              :label="t('documents.patientReports.attendanceDate')"
              required
            >
              <UInput
                v-model="form.content.date"
                :class="fieldClass"
                type="date"
              />
            </UFormField>

            <UFormField :label="t('documents.patientReports.hoursShown')">
              <USelect
                v-model="hoursMode"
                :class="fieldClass"
                :items="hoursModeOptions"
              />
            </UFormField>

            <div
              v-if="hoursMode !== 'day_only'"
              class="grid grid-cols-2 gap-2"
            >
              <UFormField :label="t('documents.patientReports.timeFrom')">
                <UInput
                  v-model="form.content.time_from"
                  :class="fieldClass"
                  type="time"
                />
              </UFormField>
              <UFormField :label="t('documents.patientReports.timeTo')">
                <UInput
                  v-model="form.content.time_to"
                  :class="fieldClass"
                  type="time"
                />
              </UFormField>
            </div>

            <UFormField :label="t('documents.patientReports.issuedTo')">
              <USelect
                v-model="form.content.attended_by"
                :class="fieldClass"
                :items="attendedByOptions"
              />
            </UFormField>

            <template v-if="form.content.attended_by === 'companion'">
              <UFormField
                :label="t('documents.patientReports.companionName')"
                :hint="t('documents.patientReports.manualEntry')"
                required
              >
                <UInput
                  v-model="form.content.companion_name"
                  :class="fieldClass"
                  :placeholder="t('documents.patientReports.companionNamePlaceholder')"
                />
              </UFormField>

              <UFormField
                :label="t('documents.patientReports.companionRelationship')"
                required
              >
                <USelect
                  v-model="form.content.companion_relationship"
                  :class="fieldClass"
                  :items="relationshipOptions"
                />
              </UFormField>
            </template>

            <div
              class="rounded-lg border border-emerald-300 bg-emerald-50/70 p-3 text-xs text-emerald-950 dark:border-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-200"
            >
              {{ t('documents.patientReports.attendancePrivacyNotice') }}
            </div>
          </template>

          <!-- Editable text of the letter (all three patient-report types) -->
          <template v-if="isPatientReportType">
            <UFormField :label="t('documents.patientReports.bodyLabel')">
              <template #hint>
                <UButton
                  v-if="bodyEdited"
                  data-testid="restore-body"
                  size="xs"
                  variant="link"
                  icon="i-lucide-rotate-ccw"
                  @click="restoreSuggestedBody"
                >
                  {{ t('documents.patientReports.restoreBody') }}
                </UButton>
              </template>
              <UTextarea
                :model-value="form.content.body"
                data-testid="report-body"
                :class="fieldClass"
                :rows="9"
                autoresize
                @update:model-value="onBodyInput"
              />
            </UFormField>
            <p
              class="text-xs text-muted-foreground"
              data-testid="body-hint"
            >
              {{ bodyEdited ? t('documents.patientReports.bodyEditedNotice') : t('documents.patientReports.bodySuggestedNotice') }}
            </p>
            <p
              v-if="form.document_type === 'attendance_certificate'"
              class="text-xs text-amber-800 dark:text-amber-300"
            >
              {{ t('documents.patientReports.attendanceBodyWarning') }}
            </p>
          </template>

          <!-- Shared practitioner signature + review checkbox for clinical reports (types 1 & 2) -->
          <template v-if="isClinicalReportType">
            <UFormField
              :label="t('documents.patientReports.signature')"
              :hint="t('documents.patientReports.userPlusLicense')"
            >
              <USelect
                v-if="professionalOptions.length > 0"
                v-model="selectedProfessionalId"
                :class="fieldClass"
                :items="professionalOptions"
                :placeholder="t('documents.patientReports.selectProfessional')"
              />
              <UInput
                v-else
                v-model="form.content.doctor_name"
                :class="fieldClass"
                :placeholder="t('documents.patientReports.selectProfessional')"
              />
              <div
                v-if="missingLicenseWarning"
                data-testid="missing-license-warning"
                class="mt-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-950/50 dark:text-amber-200"
              >
                {{ t('documents.patientReports.missingLicenseWarning') }}
              </div>
            </UFormField>

            <label
              data-testid="review-checkbox-box"
              class="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50/70 p-3 text-sm cursor-pointer dark:border-amber-700 dark:bg-amber-950/40"
            >
              <input
                v-model="form.content.reviewed"
                data-testid="review-checkbox"
                type="checkbox"
                class="mt-0.5 rounded border-default"
              >
              <span>
                {{ t('documents.patientReports.reviewCheckbox') }}
                <strong class="block text-xs font-semibold text-amber-900 dark:text-amber-200">
                  {{ t('documents.patientReports.reviewRequiredHint') }}
                </strong>
              </span>
            </label>
          </template>
        </div>

        <!-- Right column: live letter preview for the 3 patient report types -->
        <div
          v-if="isPatientReportType"
          class="lg:col-span-7"
        >
          <div class="rounded-lg border border-default bg-white text-slate-800 shadow-sm p-6 sm:p-8 min-h-[460px] flex flex-col justify-between">
            <div>
              <!-- Letterhead -->
              <div class="flex items-start justify-between border-b-2 border-[#1e3a5f] pb-3 mb-5">
                <div class="font-bold text-base text-[#1e3a5f]">
                  {{ previewClinicName }}
                </div>
                <div class="text-xs text-slate-500 text-right">
                  <div v-if="previewClinicDetails">
                    {{ previewClinicDetails }}
                  </div>
                </div>
              </div>

              <!-- Draft pending review badge -->
              <div
                v-if="isClinicalReportType && !form.content.reviewed"
                data-testid="preview-draft-badge"
                class="inline-block text-xs font-semibold text-amber-800 bg-amber-100 border border-amber-300 px-2.5 py-0.5 rounded-full mb-3"
              >
                {{ t('documents.patientReports.previewDraftBadge') }}
              </div>

              <!-- Document heading -->
              <h3 class="text-sm font-bold uppercase tracking-wide text-[#1e3a5f] mb-2">
                {{ t(`documents.types.${form.document_type}`) }}
              </h3>

              <!-- Metadata line -->
              <p class="text-xs text-slate-500 mb-4">
                {{ previewMetaLine }}
              </p>

              <!-- Body -->
              <div class="space-y-3 text-sm leading-relaxed font-serif">
                <p
                  v-if="!selectedPatient"
                  class="text-slate-400 italic font-sans"
                >
                  {{ t('documents.patientReports.previewMissingPatient') }}
                </p>
                <template v-else>
                  <p
                    v-for="(block, idx) in previewBodyBlocks"
                    :key="idx"
                    class="whitespace-pre-line"
                  >
                    {{ block }}
                  </p>
                </template>
              </div>
            </div>

            <!-- Signature -->
            <div class="mt-10 pt-4 text-xs text-slate-700">
              <div class="w-48 border-t border-slate-500 mb-1.5" />
              <template v-if="form.document_type === 'attendance_certificate'">
                <div class="font-medium">
                  {{ previewClinicName }}
                </div>
                <div class="text-slate-500">
                  {{ t('documents.patientReports.previewReceptionSignature') }}
                </div>
              </template>
              <template v-else>
                <div
                  v-if="form.content.doctor_name"
                  class="font-medium"
                >
                  {{ form.content.doctor_name }}
                </div>
                <div
                  v-if="form.content.doctor_license"
                  class="text-slate-500"
                >
                  {{ t('documents.patientReports.licenseShort') }} {{ form.content.doctor_license }}
                </div>
              </template>
            </div>
          </div>
        </div>
      </div>
    </template>

    <template #footer>
      <div class="flex flex-wrap items-center justify-end gap-2">
        <span
          v-if="isClinicalReportType && !form.content.reviewed"
          class="text-xs text-amber-700 dark:text-amber-300 mr-auto"
        >
          {{ t('documents.patientReports.reviewRequiredHint') }}
        </span>
        <UButton
          variant="ghost"
          @click="$emit('update:open', false)"
        >
          {{ t('common.cancel') }}
        </UButton>
        <template v-if="isPatientReportType">
          <UButton
            variant="soft"
            :loading="saving && !generating"
            :disabled="!canSubmit"
            data-testid="save-draft-btn"
            @click="submit"
          >
            {{ t('documents.patientReports.saveDraft') }}
          </UButton>
          <UButton
            :loading="generating"
            :disabled="!canGeneratePdf"
            data-testid="generate-pdf-btn"
            @click="submitAndGenerate"
          >
            {{ t('documents.patientReports.generatePdf') }}
          </UButton>
        </template>
        <UButton
          v-else
          :loading="saving"
          :disabled="!canSubmit"
          @click="submit"
        >
          {{ t('common.save') }}
        </UButton>
      </div>
    </template>
  </UModal>
</template>

<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import { useActiveModulesState } from '~~/app/composables/useModules'
import type { Patient, PaginatedResponse, ApiResponse, Professional } from '~~/app/types'
import { errorMessage } from '~~/app/utils/error'

const props = defineProps<{
  open: boolean
  document?: ManagedDocument | null
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  'created': []
  'updated': []
}>()

const { t, locale } = useI18n()
const api = useApi()
const toast = useToast()
const { can } = usePermissions()
const { user } = useAuth()
const { currentClinic } = useClinic()
const activeModules = useActiveModulesState()
const { createDocument, updateDocument, generateDocument } = useManagedDocuments()

const isEditing = computed(() => !!props.document)
const saving = ref(false)
const generating = ref(false)

const isAttendanceOnly = computed(
  () => !can(PERMISSIONS.generatedDocuments.write) && can(PERMISSIONS.generatedDocuments.attendanceWrite)
)

const isPatientReportType = computed(() =>
  form.document_type === 'treatment_report'
  || form.document_type === 'treatment_summary'
  || form.document_type === 'attendance_certificate'
)

const isClinicalReportType = computed(() =>
  form.document_type === 'treatment_report'
  || form.document_type === 'treatment_summary'
)

interface DocumentFormContent {
  diagnosis: string
  medications: MedicationDraft[]
  notes: string
  description: string
  recommendations: string
  valid_from: string
  valid_until: string
  referred_to: string
  specialty: string
  reason: string
  clinical_summary: string
  exam_type: string
  region: string
  clinical_question: string
  // Patient reports & attendance certificate
  addressee: string
  treatment: string
  tooth: string
  in_orthodontics: boolean
  extra: string
  body: string
  items: TreatmentSummaryItemDraft[]
  doctor_id: string | null
  doctor_name: string
  doctor_license: string
  reviewed: boolean
  date: string
  time_from: string
  time_to: string
  attended_by: 'patient' | 'companion'
  companion_name: string
  companion_relationship: string
}

function clinicTodayIso(): string {
  const tz = currentClinic.value?.timezone
  const now = new Date()
  if (tz) {
    try {
      return new Intl.DateTimeFormat('en-CA', {
        timeZone: tz,
        year: 'numeric',
        month: '2-digit',
        day: '2-digit'
      }).format(now)
    } catch {
      // Fallback below
    }
  }
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function emptyContent(): DocumentFormContent {
  return {
    diagnosis: '',
    medications: [],
    notes: '',
    description: '',
    recommendations: '',
    valid_from: '',
    valid_until: '',
    referred_to: '',
    specialty: '',
    reason: '',
    clinical_summary: '',
    exam_type: '',
    region: '',
    clinical_question: '',
    addressee: '',
    treatment: '',
    tooth: '',
    in_orthodontics: false,
    extra: '',
    body: '',
    items: [],
    doctor_id: null,
    doctor_name: '',
    doctor_license: '',
    reviewed: false,
    date: clinicTodayIso(),
    time_from: '',
    time_to: '',
    attended_by: 'patient',
    companion_name: '',
    companion_relationship: ''
  }
}

const bodyEdited = ref(false)

// Form state
const form = reactive({
  patient_id: '',
  document_type: 'prescription' as GeneratedDocumentType,
  title: '',
  content: emptyContent()
})

// Patient picker — debounced server-side search, UInputMenu pattern (#208).
interface PatientOption {
  label: string
  id: string
  displayName?: string
  nationalId?: string | null
}

const selectedPatient = ref<PatientOption | undefined>(undefined)
const searchTerm = ref('')
const patientOptions = ref<PatientOption[]>([])
const isSearching = ref(false)
let searchTimeout: ReturnType<typeof setTimeout> | null = null

const searchResultsEmpty = computed(
  () => searchTerm.value.length >= 2 && !isSearching.value && patientOptions.value.length === 0
)

watch(searchTerm, (val) => {
  if (searchTimeout) clearTimeout(searchTimeout)
  if (val.length < 2) {
    patientOptions.value = []
    return
  }
  searchTimeout = setTimeout(() => searchPatients(val), 300)
})

async function searchPatients(query: string) {
  isSearching.value = true
  try {
    const params = new URLSearchParams({ search: query, page: '1', page_size: '10' })
    const res = await api.get<PaginatedResponse<Patient>>(`/api/v1/patients?${params.toString()}`)
    patientOptions.value = res.data
      .filter(p => p.id !== form.patient_id)
      .map(p => ({
        label: `${p.last_name}, ${p.first_name}`,
        id: p.id,
        displayName: `${p.first_name} ${p.last_name}`.trim(),
        nationalId: (p as Patient & { national_id?: string | null }).national_id ?? p.billing_tax_id ?? null
      }))
    // If the current selection no longer matches the search, keep showing it.
    if (selectedPatient.value && !patientOptions.value.some(o => o.id === selectedPatient.value?.id)) {
      patientOptions.value.unshift(selectedPatient.value)
    }
  } catch {
    patientOptions.value = []
  } finally {
    isSearching.value = false
  }
}

watch(selectedPatient, (sel) => {
  const prevId = form.patient_id
  form.patient_id = sel?.id ?? ''
  if (sel?.id && sel.id !== prevId && !isEditing.value && isPatientReportType.value) {
    void preloadPatientContext(sel.id)
  }
})

// Preset selectors for addressee & clinical reason (Reka UI forbids empty string values on SelectItem)
const ADDRESSEE_DEFAULT_SENTINEL = '__to_whom__'
const addresseePreset = ref<string>(ADDRESSEE_DEFAULT_SENTINEL)
const addresseeOptions = computed(() => [
  { label: t('documents.patientReports.addresseeOptions.toWhom'), value: ADDRESSEE_DEFAULT_SENTINEL },
  { label: t('documents.patientReports.addresseeOptions.otherDentist'), value: t('documents.patientReports.addresseeOptions.otherDentist') },
  { label: t('documents.patientReports.addresseeOptions.insurance'), value: t('documents.patientReports.addresseeOptions.insurance') },
  { label: t('documents.patientReports.addresseeOptions.schoolWork'), value: t('documents.patientReports.addresseeOptions.schoolWork') },
  { label: t('documents.patientReports.addresseeOptions.patientCopy'), value: t('documents.patientReports.addresseeOptions.patientCopy') },
  { label: t('documents.patientReports.addresseeOptions.other'), value: '__other__' }
])

watch(addresseePreset, (val) => {
  if (val === ADDRESSEE_DEFAULT_SENTINEL) {
    form.content.addressee = ''
  } else if (val !== '__other__') {
    form.content.addressee = val
  }
})

const reasonPreset = ref<string>('__other__')
const reasonOptions = computed(() => [
  { label: t('documents.patientReports.reasonOptions.extensiveCaries'), value: 'extensiveCaries' },
  { label: t('documents.patientReports.reasonOptions.nonRestorableFracture'), value: 'nonRestorableFracture' },
  { label: t('documents.patientReports.reasonOptions.advancedPerio'), value: 'advancedPerio' },
  { label: t('documents.patientReports.reasonOptions.other'), value: '__other__' }
])

watch(reasonPreset, (val) => {
  if (val === 'extensiveCaries' || val === 'nonRestorableFracture' || val === 'advancedPerio') {
    form.content.reason = t(`documents.patientReports.reasonPhrases.${val}`)
  }
})

const attendedByOptions = computed(() => [
  { label: t('documents.patientReports.issuedToPatient'), value: 'patient' },
  { label: t('documents.patientReports.issuedToCompanion'), value: 'companion' }
])

const relationshipOptions = computed(() => [
  { label: t('documents.patientReports.relationships.mother'), value: t('documents.patientReports.relationships.mother') },
  { label: t('documents.patientReports.relationships.father'), value: t('documents.patientReports.relationships.father') },
  { label: t('documents.patientReports.relationships.guardian'), value: t('documents.patientReports.relationships.guardian') },
  { label: t('documents.patientReports.relationships.otherRelative'), value: t('documents.patientReports.relationships.otherRelative') }
])

watch(() => form.content.attended_by, (val) => {
  if (val === 'companion' && !form.content.companion_relationship) {
    form.content.companion_relationship = t('documents.patientReports.relationships.mother')
  }
})

// Professionals dropdown (for clinical reports types 1 & 2)
const professionals = ref<Professional[]>([])
const selectedProfessionalId = ref<string>('')

const professionalOptions = computed(() =>
  professionals.value.map((p) => {
    const fullName = `${p.first_name} ${p.last_name}`.trim()
    const lic = p.professional_id?.trim()
    return {
      label: lic ? `${fullName} · ${t('documents.patientReports.licenseShort')} ${lic}` : fullName,
      value: p.id
    }
  })
)

const selectedProfessional = computed(() =>
  professionals.value.find(p => p.id === selectedProfessionalId.value) ?? null
)

const missingLicenseWarning = computed(() => {
  if (!isClinicalReportType.value) return false
  if (selectedProfessional.value) {
    return !selectedProfessional.value.professional_id?.trim()
  }
  return !!form.content.doctor_name.trim() && !form.content.doctor_license.trim()
})

watch(selectedProfessionalId, (id) => {
  const pro = professionals.value.find(p => p.id === id)
  if (pro) {
    form.content.doctor_id = pro.id
    form.content.doctor_name = `${pro.first_name} ${pro.last_name}`.trim()
    form.content.doctor_license = pro.professional_id?.trim() ?? ''
  }
})

async function loadProfessionals() {
  try {
    const res = await api.get<PaginatedResponse<Professional>>('/api/v1/auth/professionals', {
      errorToast: false
    })
    professionals.value = res.data || []
  } catch {
    professionals.value = []
  }

  if (form.content.doctor_id && professionals.value.some(p => p.id === form.content.doctor_id)) {
    selectedProfessionalId.value = form.content.doctor_id
    return
  }

  if (!form.content.doctor_name) {
    const currentUserId = user.value?.id
    const currentPro = professionals.value.find(p => p.id === currentUserId)
    const fallbackPro = currentPro ?? professionals.value[0]
    if (fallbackPro) {
      selectedProfessionalId.value = fallbackPro.id
      form.content.doctor_id = fallbackPro.id
      form.content.doctor_name = `${fallbackPro.first_name} ${fallbackPro.last_name}`.trim()
      form.content.doctor_license = fallbackPro.professional_id?.trim() ?? ''
    } else if (user.value) {
      form.content.doctor_name = `${user.value.first_name} ${user.value.last_name}`.trim()
      form.content.doctor_license = user.value.professional_id?.trim() ?? ''
    }
  }
}

// Decoupled clinical & agenda preloading
function isModuleActive(name: string): boolean {
  const list = activeModules.value
  if (!list) return true
  return list.some(m => m.name === name)
}

function formatFdiTooth(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined) return ''
  const s = String(raw).trim()
  if (/^\d{2}$/.test(s)) return `${s[0]}.${s[1]}`
  return s
}

function pickCatalogName(names: Record<string, string> | undefined | null): string {
  if (!names) return ''
  return names[locale.value] || names.es || names.en || Object.values(names)[0] || ''
}

interface PlannedChoice {
  label: string
  value: string
  treatment: string
  tooth: string
}

const plannedTreatmentChoices = ref<PlannedChoice[]>([])
const selectedPlannedChoice = ref<string>('')

watch(selectedPlannedChoice, (val) => {
  const match = plannedTreatmentChoices.value.find(c => c.value === val)
  if (match) {
    form.content.treatment = match.treatment
    form.content.tooth = match.tooth
  }
})

// Attendance certificate appointments & hours
interface AttendanceAppointmentItem {
  id: string
  date: string
  scheduledFrom: string
  scheduledTo: string
  realFrom: string | null
  realTo: string | null
  label: string
}

const patientAppointments = ref<AttendanceAppointmentItem[]>([])
const selectedAppointmentId = ref<string>('')
const hoursMode = ref<'real' | 'scheduled' | 'day_only'>('day_only')

const selectedAppointment = computed(() =>
  patientAppointments.value.find(a => a.id === selectedAppointmentId.value) ?? null
)

const appointmentOptions = computed(() =>
  patientAppointments.value.map(a => ({ label: a.label, value: a.id }))
)

const hoursModeOptions = computed(() => {
  const apt = selectedAppointment.value
  const opts: Array<{ label: string, value: 'real' | 'scheduled' | 'day_only' }> = []
  if (apt?.realFrom && apt?.realTo) {
    opts.push({
      label: t('documents.patientReports.hoursReal', { from: apt.realFrom, to: apt.realTo }),
      value: 'real'
    })
  }
  if (apt?.scheduledFrom && apt?.scheduledTo) {
    opts.push({
      label: t('documents.patientReports.hoursScheduled', { from: apt.scheduledFrom, to: apt.scheduledTo }),
      value: 'scheduled'
    })
  } else if (!apt) {
    opts.push({
      label: t('documents.patientReports.hoursScheduled', {
        from: form.content.time_from || '--:--',
        to: form.content.time_to || '--:--'
      }),
      value: 'scheduled'
    })
  }
  opts.push({
    label: t('documents.patientReports.hoursDayOnly'),
    value: 'day_only'
  })
  return opts
})

function formatWallClockDate(iso: string): string {
  const tz = currentClinic.value?.timezone
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10)
  try {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: tz || undefined,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit'
    }).format(d)
  } catch {
    return iso.slice(0, 10)
  }
}

function formatWallClockHHMM(iso: string): string {
  const tz = currentClinic.value?.timezone
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  try {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: tz || undefined,
      hour: '2-digit',
      minute: '2-digit',
      hour12: false
    }).format(d)
  } catch {
    return iso.slice(11, 16)
  }
}

function applyAppointmentHours(apt: AttendanceAppointmentItem, mode?: 'real' | 'scheduled' | 'day_only') {
  form.content.date = apt.date
  const chosen = mode ?? (apt.realFrom && apt.realTo ? 'real' : 'scheduled')
  hoursMode.value = chosen
  if (chosen === 'real' && apt.realFrom && apt.realTo) {
    form.content.time_from = apt.realFrom
    form.content.time_to = apt.realTo
  } else if (chosen === 'scheduled') {
    form.content.time_from = apt.scheduledFrom
    form.content.time_to = apt.scheduledTo
  } else {
    form.content.time_from = ''
    form.content.time_to = ''
  }
}

watch(selectedAppointmentId, async (aptId) => {
  const apt = patientAppointments.value.find(a => a.id === aptId)
  if (!apt) return
  // Fetch detail to inspect status transition events (checked_in / completed).
  if (apt.realFrom === null && isModuleActive('agenda') && can(PERMISSIONS.appointments.read)) {
    try {
      const detail = await api.get<{
        data: { history?: Array<{ to_status: string, changed_at: string }> }
      }>(`/api/v1/agenda/appointments/${encodeURIComponent(aptId)}`, { errorToast: false })
      const events = detail.data?.history || []
      const checkedIn = events.find(e => e.to_status === 'checked_in')
      const completed = [...events].reverse().find(e => e.to_status === 'completed')
      if (checkedIn && completed) {
        const realFrom = formatWallClockHHMM(checkedIn.changed_at)
        const realTo = formatWallClockHHMM(completed.changed_at)
        if (realFrom && realTo && realTo >= realFrom) {
          apt.realFrom = realFrom
          apt.realTo = realTo
        }
      }
    } catch {
      // Keep scheduled hours if status history is unavailable.
    }
  }
  applyAppointmentHours(apt)
})

watch(hoursMode, (mode) => {
  const apt = selectedAppointment.value
  if (mode === 'day_only') {
    form.content.time_from = ''
    form.content.time_to = ''
  } else if (apt) {
    if (mode === 'real' && apt.realFrom && apt.realTo) {
      form.content.time_from = apt.realFrom
      form.content.time_to = apt.realTo
    } else if (mode === 'scheduled') {
      form.content.time_from = apt.scheduledFrom
      form.content.time_to = apt.scheduledTo
    }
  }
})

async function preloadPatientContext(patientId: string) {
  if (!patientId) return

  if (form.document_type === 'treatment_report') {
    await Promise.all([
      preloadPlannedTreatments(patientId),
      preloadOrthodonticsStatus(patientId)
    ])
  } else if (form.document_type === 'treatment_summary') {
    await preloadCompletedTreatments(patientId)
  } else if (form.document_type === 'attendance_certificate') {
    await preloadAppointments(patientId)
  }
}

async function preloadPlannedTreatments(patientId: string) {
  const choices: PlannedChoice[] = []
  if (isModuleActive('odontogram') && can(PERMISSIONS.odontogram.treatmentsRead)) {
    try {
      const res = await api.get<{
        data: Array<{
          id: string
          status: string
          clinical_type: string
          catalog_item?: { names?: Record<string, string> } | null
          teeth?: Array<{ tooth_number: string | number }>
        }>
      }>(`/api/v1/odontogram/patients/${encodeURIComponent(patientId)}/treatments`, { errorToast: false })
      for (const tr of res.data || []) {
        if (tr.status === 'planned' || tr.status === 'in_progress') {
          const name = pickCatalogName(tr.catalog_item?.names) || tr.clinical_type
          const tooth = (tr.teeth || []).map(x => formatFdiTooth(x.tooth_number)).filter(Boolean).join(', ')
          choices.push({
            value: tr.id,
            treatment: name,
            tooth,
            label: tooth ? `${name} · ${tooth}` : name
          })
        }
      }
    } catch {
      // Optional cross-module lookup.
    }
  }
  plannedTreatmentChoices.value = choices
  if (choices.length > 0 && !form.content.treatment) {
    selectedPlannedChoice.value = choices[0]!.value
    form.content.treatment = choices[0]!.treatment
    form.content.tooth = choices[0]!.tooth
  }
}

async function preloadCompletedTreatments(patientId: string) {
  const items: TreatmentSummaryItemDraft[] = []
  if (isModuleActive('odontogram') && can(PERMISSIONS.odontogram.treatmentsRead)) {
    try {
      const res = await api.get<{
        data: Array<{
          status: string
          clinical_type: string
          performed_at?: string | null
          recorded_at?: string | null
          catalog_item?: { names?: Record<string, string> } | null
          teeth?: Array<{ tooth_number: string | number }>
        }>
      }>(`/api/v1/odontogram/patients/${encodeURIComponent(patientId)}/treatments`, { errorToast: false })
      for (const tr of res.data || []) {
        if (tr.status === 'completed' || tr.status === 'performed') {
          const name = pickCatalogName(tr.catalog_item?.names) || tr.clinical_type
          const tooth = (tr.teeth || []).map(x => formatFdiTooth(x.tooth_number)).filter(Boolean).join(', ')
          const rawDate = tr.performed_at || tr.recorded_at || ''
          items.push({
            date: rawDate ? formatWallClockDate(rawDate) : '',
            treatment: name,
            tooth
          })
        }
      }
    } catch {
      // Optional cross-module lookup.
    }
  }
  if (items.length > 0 && form.content.items.length === 0) {
    form.content.items = items
  }
}

async function preloadOrthodonticsStatus(patientId: string) {
  if (!isModuleActive('orthodontics') || !can(PERMISSIONS.orthodontics.casesRead)) return
  try {
    const res = await api.get<{ data: Array<{ status: string }> }>(
      '/api/v1/orthodontics/cases',
      { query: { patient_id: patientId }, errorToast: false }
    )
    const active = (res.data || []).some(c => c.status === 'active' || c.status === 'in_treatment')
    form.content.in_orthodontics = active
  } catch {
    // Optional cross-module lookup.
  }
}

async function preloadAppointments(patientId: string) {
  patientAppointments.value = []
  selectedAppointmentId.value = ''
  if (!isModuleActive('agenda') || !can(PERMISSIONS.appointments.read)) return
  try {
    const res = await api.get<PaginatedResponse<{
      id: string
      start_time: string
      end_time: string
      status: string
    }>>('/api/v1/agenda/appointments', {
      query: { patient_id: patientId, page_size: 20 },
      errorToast: false
    })
    const valid = (res.data || [])
      .filter(a => a.status !== 'cancelled' && a.status !== 'no_show')
      .sort((a, b) => b.start_time.localeCompare(a.start_time))
      .map((a): AttendanceAppointmentItem => {
        const d = formatWallClockDate(a.start_time)
        const sFrom = formatWallClockHHMM(a.start_time)
        const sTo = formatWallClockHHMM(a.end_time)
        return {
          id: a.id,
          date: d,
          scheduledFrom: sFrom,
          scheduledTo: sTo,
          realFrom: null,
          realTo: null,
          label: `${formatPreviewDate(d)} · ${sFrom}–${sTo}`
        }
      })
    patientAppointments.value = valid
    if (valid.length > 0) {
      selectedAppointmentId.value = valid[0]!.id
    }
  } catch {
    // Optional cross-module lookup.
  }
}

// Auto-fill default title & load context when switching to one of the 3 new types
const defaultTitles = computed<Record<string, string>>(() => ({
  treatment_report: t('documents.types.treatment_report'),
  treatment_summary: t('documents.types.treatment_summary'),
  attendance_certificate: t('documents.types.attendance_certificate')
}))

watch(() => form.document_type, (nextType, prevType) => {
  if (isEditing.value) return
  bodyEdited.value = false
  const prevDefault = prevType ? defaultTitles.value[prevType] : ''
  if ((!form.title || form.title === prevDefault) && defaultTitles.value[nextType]) {
    form.title = defaultTitles.value[nextType]!
  }
  if (nextType === 'treatment_report' || nextType === 'treatment_summary') {
    if (professionals.value.length === 0) {
      void loadProfessionals()
    }
    if (nextType === 'treatment_report' && !form.content.reason) {
      reasonPreset.value = 'extensiveCaries'
      form.content.reason = t('documents.patientReports.reasonPhrases.extensiveCaries')
    }
  }
  if (form.patient_id && (nextType === 'treatment_report' || nextType === 'treatment_summary' || nextType === 'attendance_certificate')) {
    void preloadPatientContext(form.patient_id)
  }
})

// (Re)initialise the form on every opening, not only when `document`
// changes: "New document" passes null each time, so a create or a
// cancelled draft would otherwise come back on the next opening (#1232).
watch(
  [() => props.open, () => props.document],
  ([open, doc]) => {
    if (!open) return
    plannedTreatmentChoices.value = []
    bodyEdited.value = false
    selectedPlannedChoice.value = ''
    patientAppointments.value = []
    selectedAppointmentId.value = ''
    if (doc) {
      form.patient_id = doc.patient_id
      form.document_type = doc.document_type
      form.title = doc.title
      // Deep copy: medications and summary items are nested objects, and editing
      // them must not mutate the page's document (a cancelled edit would come back).
      form.content = { ...emptyContent(), ...(JSON.parse(JSON.stringify(doc.content ?? {})) as Partial<DocumentFormContent>) }
      addresseePreset.value = form.content.addressee
        ? (addresseeOptions.value.some(o => o.value === form.content.addressee) ? form.content.addressee : '__other__')
        : ADDRESSEE_DEFAULT_SENTINEL
      reasonPreset.value = '__other__'
      bodyEdited.value = Boolean(form.content.body?.trim())
      hoursMode.value = form.content.time_from && form.content.time_to ? 'scheduled' : 'day_only'
      selectedPatient.value = { id: doc.patient_id, label: '' }
      // Resolve the patient name so the UInputMenu shows a label in edit mode.
      api.get<ApiResponse<Patient>>(`/api/v1/patients/${doc.patient_id}`).then((res) => {
        const p = res.data
        selectedPatient.value = {
          id: p.id,
          label: `${p.first_name} ${p.last_name}`,
          displayName: `${p.first_name} ${p.last_name}`.trim(),
          nationalId: (p as Patient & { national_id?: string | null }).national_id ?? p.billing_tax_id ?? null
        }
      }).catch(() => { /* label stays blank; id is what matters */ })
      if (doc.document_type === 'treatment_report' || doc.document_type === 'treatment_summary') {
        void loadProfessionals()
      }
    } else {
      form.patient_id = ''
      form.document_type = isAttendanceOnly.value ? 'attendance_certificate' : 'prescription'
      form.title = isAttendanceOnly.value ? t('documents.types.attendance_certificate') : ''
      form.content = emptyContent()
      addresseePreset.value = ADDRESSEE_DEFAULT_SENTINEL
      reasonPreset.value = 'extensiveCaries'
      hoursMode.value = 'day_only'
      selectedPatient.value = undefined
      searchTerm.value = ''
      patientOptions.value = []
      selectedProfessionalId.value = ''
    }
  },
  { immediate: true }
)

// Options
const documentTypeOptions = computed(() => {
  if (isAttendanceOnly.value) {
    return [
      { label: t('documents.types.attendance_certificate'), value: 'attendance_certificate' }
    ]
  }
  return [
    { label: t('documents.types.prescription'), value: 'prescription' },
    { label: t('documents.types.medical_certificate'), value: 'medical_certificate' },
    { label: t('documents.types.referral'), value: 'referral' },
    { label: t('documents.types.radiology_request'), value: 'radiology_request' },
    { label: t('documents.types.treatment_report'), value: 'treatment_report' },
    { label: t('documents.types.treatment_summary'), value: 'treatment_summary' },
    { label: t('documents.types.attendance_certificate'), value: 'attendance_certificate' }
  ]
})

// Preview computed helpers
const fieldClass = computed(() => (isPatientReportType.value ? 'w-full' : ''))

const previewClinicName = computed(() => currentClinic.value?.name || 'Dental Clinic')
const previewClinicDetails = computed(() => {
  const c = currentClinic.value
  if (!c) return ''
  return [c.phone, c.email].filter(Boolean).join(' · ')
})

const previewPatientName = computed(
  () => selectedPatient.value?.displayName || selectedPatient.value?.label || ''
)

// Same day/month/year order as the generated PDF (format_pdf_date).
function formatPreviewDate(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso)
  if (!m) return iso
  const [, y, mo, d] = m
  return locale.value === 'es' ? `${d}/${mo}/${y}` : `${mo}/${d}/${y}`
}

const previewMetaLine = computed(() => {
  const parts: string[] = [formatPreviewDate(clinicTodayIso())]
  if (
    previewPatientName.value
    && !(form.document_type === 'attendance_certificate' && form.content.attended_by === 'companion')
  ) {
    let pat = `${t('documents.patient')}: ${previewPatientName.value}`
    if (selectedPatient.value?.nationalId) {
      pat += ` · ${selectedPatient.value.nationalId}`
    }
    parts.push(pat)
  }
  if (form.content.addressee.trim()) {
    parts.push(`${t('documents.patientReports.addressee')}: ${form.content.addressee.trim()}`)
  }
  return parts.join(' · ')
})

// Catalog names start with a capital ("Exodoncia"); after a colon a common
// noun reads better in lower case. Acronyms/proper names ("TAC", "RX") stay.
function lowerFirstTreatment(value: string): string {
  if (value.length > 1 && value[0] === value[0]!.toUpperCase() && value[1] === value[1]!.toLowerCase()) {
    return value[0]!.toLowerCase() + value.slice(1)
  }
  return value
}

const previewTreatmentReportBody = computed(() => {
  const pat = previewPatientName.value
  const raw = form.content.treatment.trim() || '...'
  const tooth = form.content.tooth.trim()
  const reason = form.content.reason.trim()
  const ortho = form.content.in_orthodontics
  if (locale.value === 'es') {
    const tr = lowerFirstTreatment(raw)
    const toothPart = tooth ? ` (pieza ${tooth})` : ''
    const reasonPart = reason ? `, debido a que ${reason}` : ''
    const orthoPart = ortho ? ' y se encuentra actualmente en tratamiento de ortodoncia' : ''
    return `El/la paciente ${pat} necesita el siguiente tratamiento: ${tr}${toothPart}${reasonPart}${orthoPart}.`
  }
  const tr = lowerFirstTreatment(raw)
  const toothPart = tooth ? ` (tooth ${tooth})` : ''
  const reasonPart = reason ? `, because ${reason}` : ''
  const orthoPart = ortho ? ' and is currently undergoing orthodontic treatment' : ''
  return `Patient ${pat} requires the following treatment: ${tr}${toothPart}${reasonPart}${orthoPart}.`
})

const previewSummaryIntro = computed(() => {
  const pat = previewPatientName.value
  if (locale.value === 'es') {
    return `El/la paciente ${pat} ha recibido en esta clínica los siguientes tratamientos:`
  }
  return `Patient ${pat} has received the following treatments at this clinic:`
})

function formatPreviewSummaryItem(item: TreatmentSummaryItemDraft): string {
  const parts = [item.date, item.treatment].filter(Boolean)
  if (item.tooth) {
    parts.push(locale.value === 'es' ? `pieza ${item.tooth}` : `tooth ${item.tooth}`)
  }
  return parts.join(' · ')
}

const previewAttendanceBody = computed(() => {
  const pat = previewPatientName.value
  const d = formatPreviewDate(form.content.date || clinicTodayIso())
  const hasTime = Boolean(form.content.time_from && form.content.time_to)
  if (locale.value === 'es') {
    const timePart = hasTime ? `, de ${form.content.time_from} a ${form.content.time_to} h` : ''
    if (form.content.attended_by === 'companion') {
      const comp = form.content.companion_name.trim() || '...'
      const rel = form.content.companion_relationship.trim() || '...'
      return `Se certifica que ${comp}, ${rel}, acompañó a ${pat} a la clínica el ${d}${timePart}.`
    }
    return `Se certifica que ${pat} estuvo en esta clínica el ${d}${timePart}.`
  }
  const timePart = hasTime ? `, from ${form.content.time_from} to ${form.content.time_to}` : ''
  if (form.content.attended_by === 'companion') {
    const comp = form.content.companion_name.trim() || '...'
    const rel = form.content.companion_relationship.trim() || '...'
    return `This certifies that ${comp}, ${rel}, accompanied ${pat} to the clinic on ${d}${timePart}.`
  }
  return `This certifies that ${pat} attended this clinic on ${d}${timePart}.`
})

const previewClosingLine = computed(() => {
  const addr = form.content.addressee.trim()
  if (locale.value === 'es') {
    return addr
      ? `Y para que conste, se expide el presente documento para su presentación ante: ${addr}.`
      : 'Y para que conste, se expide el presente documento a petición del interesado.'
  }
  return addr
    ? `This document is issued for submission to: ${addr}.`
    : 'This document is issued at the request of the interested party.'
})

// Editable letter text. It starts as the proposed wording (rebuilt while the user
// has not touched it) and becomes the user's own text after the first keystroke.
const suggestedBody = computed(() => {
  if (!isPatientReportType.value || !selectedPatient.value) return ''
  const parts: string[] = []
  if (form.document_type === 'treatment_report') {
    parts.push(previewTreatmentReportBody.value)
  } else if (form.document_type === 'treatment_summary') {
    const lines = form.content.items.map(i => `• ${formatPreviewSummaryItem(i)}`)
    parts.push([previewSummaryIntro.value, ...lines].join('\n'))
  } else {
    parts.push(previewAttendanceBody.value)
  }
  if (form.document_type !== 'attendance_certificate' && form.content.extra.trim()) {
    parts.push(form.content.extra.trim())
  }
  parts.push(previewClosingLine.value)
  return parts.join('\n\n')
})

watch(suggestedBody, (val) => {
  if (!bodyEdited.value) form.content.body = val
}, { immediate: true })

function onBodyInput(val: string) {
  form.content.body = val
  bodyEdited.value = true
}

function restoreSuggestedBody() {
  bodyEdited.value = false
  form.content.body = suggestedBody.value
}

function payloadBody(): string {
  return form.content.body.trim()
}

const previewBodyBlocks = computed(() =>
  form.content.body.split(/\n\s*\n/).map(b => b.trim()).filter(Boolean)
)

// Client-side validation — save disabled until the minimal invariants
// hold; the server is the authority for everything else.
const canSubmit = computed(() => {
  if (!form.patient_id || form.title.trim().length === 0) return false
  if (form.document_type === 'attendance_certificate') {
    if (!form.content.date) return false
    if (
      form.content.attended_by === 'companion'
      && (!form.content.companion_name.trim() || !form.content.companion_relationship.trim())
    ) {
      return false
    }
  }
  return true
})

const canGeneratePdf = computed(() => {
  if (!canSubmit.value) return false
  if (isClinicalReportType.value && !form.content.reviewed) return false
  return true
})

function buildContentPayload(): Record<string, unknown> {
  if (form.document_type === 'treatment_report') {
    return {
      addressee: form.content.addressee,
      treatment: form.content.treatment,
      tooth: form.content.tooth,
      reason: form.content.reason,
      in_orthodontics: form.content.in_orthodontics,
      extra: form.content.extra,
      body: payloadBody(),
      doctor_id: form.content.doctor_id,
      doctor_name: form.content.doctor_name,
      doctor_license: form.content.doctor_license,
      reviewed: form.content.reviewed
    }
  }
  if (form.document_type === 'treatment_summary') {
    return {
      addressee: form.content.addressee,
      items: form.content.items.map(i => ({
        date: i.date,
        treatment: i.treatment,
        tooth: i.tooth
      })),
      extra: form.content.extra,
      body: payloadBody(),
      doctor_id: form.content.doctor_id,
      doctor_name: form.content.doctor_name,
      doctor_license: form.content.doctor_license,
      reviewed: form.content.reviewed
    }
  }
  if (form.document_type === 'attendance_certificate') {
    // Strictly only non-clinical attendance fields (backend uses extra="forbid").
    return {
      addressee: form.content.addressee,
      date: form.content.date,
      time_from: form.content.time_from || null,
      time_to: form.content.time_to || null,
      attended_by: form.content.attended_by,
      body: payloadBody(),
      companion_name: form.content.attended_by === 'companion' ? form.content.companion_name : null,
      companion_relationship: form.content.attended_by === 'companion' ? form.content.companion_relationship : null
    }
  }
  return form.content as unknown as Record<string, unknown>
}

// Methods
function addMedication() {
  form.content.medications.push({ name: '', dose: '', frequency: '', duration: '', notes: '' })
}

function addSummaryItem() {
  form.content.items.push({ date: clinicTodayIso(), treatment: '', tooth: '' })
}

function removeSummaryItem(idx: number) {
  form.content.items.splice(idx, 1)
}

async function saveDocumentRecord(): Promise<string | null> {
  const payload = buildContentPayload()
  if (isEditing.value && props.document) {
    const res = await updateDocument(props.document.id, {
      title: form.title,
      content: payload
    })
    return res.data.id
  }
  const res = await createDocument({
    patient_id: form.patient_id,
    document_type: form.document_type,
    title: form.title,
    content: payload
  })
  return res.data.id
}

async function submit() {
  saving.value = true
  try {
    await saveDocumentRecord()
    if (isEditing.value) {
      toast.add({ title: t('documents.messages.updated'), color: 'success' })
      emit('updated')
    } else {
      toast.add({ title: t('documents.messages.created'), color: 'success' })
      emit('created')
    }
  } catch (error: unknown) {
    toast.add({ title: errorMessage(error, t('common.error')), color: 'error' })
  } finally {
    saving.value = false
  }
}

async function submitAndGenerate() {
  if (!canGeneratePdf.value) return
  saving.value = true
  generating.value = true
  try {
    const id = await saveDocumentRecord()
    if (id) {
      await generateDocument(id, locale.value)
      toast.add({ title: t('documents.messages.generated'), color: 'success' })
      if (isEditing.value) {
        emit('updated')
      } else {
        emit('created')
      }
    }
  } catch (error: unknown) {
    toast.add({ title: errorMessage(error, t('common.error')), color: 'error' })
  } finally {
    generating.value = false
    saving.value = false
  }
}
</script>
