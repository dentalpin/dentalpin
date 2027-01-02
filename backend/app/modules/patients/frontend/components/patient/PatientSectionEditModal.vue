<script setup lang="ts">
import type {
  PatientExtended,
  PatientExtendedUpdate,
  EmergencyContact,
  LegalGuardian,
  MedicalHistory,
  PatientAddress,
  PatientBillingAddress
} from '~~/app/types'
import { guardianServerErrors, isEmptyGuardian } from '~/utils/legalGuardian'
import { errorMessage } from '~~/app/utils/error'
import { activeGuardian, billingFromGuardian, hasBillingData, patientAddressParts } from '../../utils/guardianBilling'

type SectionType = 'demographics' | 'emergency' | 'guardian' | 'billing' | 'medical'

interface Props {
  open: boolean
  section: SectionType
  patient: PatientExtended
  /** Undefined until it loaded: there is nothing safe to edit before that. */
  medicalHistory?: MedicalHistory
  medicalHistoryError?: string | null
  isSavingMedical?: boolean
  copyGuardianOnOpen?: boolean
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  'save': [section: SectionType, data: Record<string, unknown>]
  'saveMedical': [history: MedicalHistory]
  'editGuardian': []
}>()

const { t } = useI18n()
const api = useApi()
const toast = useToast()

const isSubmitting = ref(false)

// Section titles
const sectionTitles: Record<SectionType, string> = {
  demographics: 'patients.editDemographics',
  emergency: 'patients.editEmergencyContact',
  guardian: 'patients.legalGuardian.title',
  billing: 'patients.editBilling',
  medical: 'patients.editMedicalHistory'
}

const modalTitle = computed(() => t(sectionTitles[props.section]))

const emptyAddress = (): PatientAddress => ({ street: '', city: '', postal_code: '', province: '', country: 'ES' })

// Send the address as entered; null only when every line is blank
// (country alone does not count, it always defaults to ES). #1092
function addressPayload<T extends PatientAddress>(address: T | null | undefined): T | null {
  if (!address) return null
  const lines = [address.street, address.city, address.postal_code, address.province]
  return lines.some(line => line?.trim()) ? { ...address } : null
}

// Form data for demographics
const demographicsForm = reactive({
  first_name: '',
  last_name: '',
  phone: '',
  secondary_phones: [] as Array<{ number: string, label: string }>,
  email: '',
  date_of_birth: '',
  notes: '',
  do_not_contact: false as boolean,
  gender: undefined as string | undefined,
  national_id: '',
  national_id_type: undefined as string | undefined,
  profession: '',
  workplace: '',
  preferred_language: 'es',
  address: {
    street: '',
    city: '',
    postal_code: '',
    province: '',
    country: 'ES'
  } as PatientAddress
})

// Form data for emergency contact
const emergencyForm = ref<EmergencyContact | null>(null)

// Form data for legal guardian
const guardianForm = ref<LegalGuardian | null>(null)
const guardianEditor = ref<{
  canSave: boolean
  needsReview: boolean
  reviewFields: () => void
  showServerErrors: (fields: ReturnType<typeof guardianServerErrors>['fields']) => void
}>()
const originalGuardian = ref<LegalGuardian | null>(null)
const guardianError = ref(false)
const guardianUnchanged = computed(() => {
  const draft = guardianForm.value
  const original = originalGuardian.value
  if (!draft) return true
  if (!original) return isEmptyGuardian(draft)
  return (['name', 'relationship', 'dni', 'phone', 'email', 'address', 'notes'] as const)
    .every(field => (draft[field] ?? '') === (original[field] ?? ''))
})

// The form edits in place, so it gets its own copy: Cancel discards it (#1045).
const medicalDraft = ref<MedicalHistory | null>(null)

// Form data for billing
const billingForm = reactive({
  billing_name: '',
  billing_tax_id: '',
  billing_email: '',
  billing_address: {
    street: '',
    city: '',
    postal_code: '',
    province: '',
    country: 'ES'
  } as PatientBillingAddress
})

const guardianCopied = ref(false)
const confirmGuardianCopy = ref(false)
const billingGuardian = computed(() => activeGuardian(props.patient.legal_guardian))
const guardianCopyAvailable = computed(() => !!billingFromGuardian(props.patient.legal_guardian))

function copyGuardian() {
  const draft = billingFromGuardian(props.patient.legal_guardian, props.patient.address?.country || 'ES')
  if (!draft) return
  Object.assign(billingForm, draft)
  guardianCopied.value = true
  confirmGuardianCopy.value = false
}

function requestGuardianCopy() {
  if (!guardianCopyAvailable.value) return
  if (hasBillingData(billingForm)) confirmGuardianCopy.value = true
  else copyGuardian()
}

function usePatientAddress() {
  Object.assign(billingForm.billing_address, patientAddressParts(props.patient.address))
}

// Gender options
const genderOptions = computed(() => [
  { label: t('patients.gender.male'), value: 'male' },
  { label: t('patients.gender.female'), value: 'female' },
  { label: t('patients.gender.other'), value: 'other' },
  { label: t('patients.gender.preferNotSay'), value: 'prefer_not_say' }
])

// National ID type options
const nationalIdTypeOptions = computed(() => [
  { label: 'DNI', value: 'dni' },
  { label: 'NIE', value: 'nie' },
  { label: t('patients.passport'), value: 'passport' }
])

// What the form held when it opened. The patient prop can be older than
// the record (the consent wizard saves ID, birth date and phone without
// the page reloading it), so a save sends only the fields the user
// changed; resending the rest would write the old values back.
let openedWith: Partial<PatientExtendedUpdate> | null = null

// Initialize form data when modal opens
watch(() => props.open, (isOpen) => {
  if (isOpen && props.patient) {
    initializeForm()
    openedWith = props.section === 'demographics' ? JSON.parse(JSON.stringify(demographicsPayload())) : null
  }
}, { immediate: true })

// Opened by deep link, the modal can be up before the history arrives.
watch(() => props.medicalHistory, () => {
  if (props.open && props.section === 'medical' && !medicalDraft.value) initializeForm()
})

function initializeForm() {
  if (props.section === 'demographics') {
    demographicsForm.first_name = props.patient.first_name
    demographicsForm.last_name = props.patient.last_name
    demographicsForm.phone = props.patient.phone || ''
    demographicsForm.secondary_phones = (props.patient.secondary_phones || []).map(item => ({ ...item }))
    demographicsForm.email = props.patient.email || ''
    demographicsForm.date_of_birth = props.patient.date_of_birth || ''
    demographicsForm.notes = props.patient.notes || ''
    demographicsForm.do_not_contact = props.patient.do_not_contact ?? false
    demographicsForm.gender = props.patient.gender
    demographicsForm.national_id = props.patient.national_id || ''
    demographicsForm.national_id_type = props.patient.national_id_type
    demographicsForm.profession = props.patient.profession || ''
    demographicsForm.workplace = props.patient.workplace || ''
    demographicsForm.preferred_language = props.patient.preferred_language || 'es'
    demographicsForm.address = props.patient.address ? { ...props.patient.address } : emptyAddress()
  } else if (props.section === 'emergency') {
    emergencyForm.value = props.patient.emergency_contact ? { ...props.patient.emergency_contact } : null
  } else if (props.section === 'guardian') {
    originalGuardian.value = props.patient.legal_guardian ? { ...props.patient.legal_guardian } : null
    guardianForm.value = originalGuardian.value ? { ...originalGuardian.value } : null
    guardianError.value = false
  } else if (props.section === 'medical') {
    medicalDraft.value = props.medicalHistory
      ? JSON.parse(JSON.stringify(props.medicalHistory)) as MedicalHistory
      : null
  } else if (props.section === 'billing') {
    billingForm.billing_name = props.patient.billing_name || ''
    billingForm.billing_tax_id = props.patient.billing_tax_id || ''
    billingForm.billing_email = props.patient.billing_email || ''
    billingForm.billing_address = props.patient.billing_address ? { ...props.patient.billing_address } : emptyAddress()
    guardianCopied.value = false
    confirmGuardianCopy.value = false
    if (props.copyGuardianOnOpen) requestGuardianCopy()
  }
}

// The PUT body a demographics save would send for the form as it is.
function demographicsPayload(): Partial<PatientExtendedUpdate> {
  const address = addressPayload(demographicsForm.address)
    || (props.patient.address?.country && demographicsForm.address.country?.trim() ? { ...demographicsForm.address } : null)
  return {
    first_name: demographicsForm.first_name,
    last_name: demographicsForm.last_name,
    phone: demographicsForm.phone || null,
    ...(props.patient.secondary_phones !== undefined || demographicsForm.secondary_phones.length > 0 ? { secondary_phones: demographicsForm.secondary_phones.filter(item => item.number.trim() && item.label.trim()) } : {}),
    email: demographicsForm.email || null,
    date_of_birth: demographicsForm.date_of_birth || null,
    notes: demographicsForm.notes || null,
    do_not_contact: demographicsForm.do_not_contact,
    gender: demographicsForm.gender || null,
    national_id: demographicsForm.national_id || null,
    national_id_type: demographicsForm.national_id_type || null,
    profession: demographicsForm.profession || null,
    workplace: demographicsForm.workplace || null,
    preferred_language: demographicsForm.preferred_language || 'es',
    address
  }
}

function changedFields(current: Record<string, unknown>, initial: Record<string, unknown>) {
  return Object.fromEntries(
    Object.entries(current).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(initial[key]))
  ) as Partial<PatientExtendedUpdate>
}

function closeModal() {
  emit('update:open', false)
}

async function handleSave(removeGuardian = false) {
  if (isSubmitting.value) return
  if (props.section === 'guardian') {
    if (removeGuardian && !originalGuardian.value) return
    if (!removeGuardian && guardianUnchanged.value) return closeModal()
    if (!removeGuardian && !canSave.value) return
    guardianError.value = false
  }
  if (props.section === 'medical') {
    if (medicalDraft.value) emit('saveMedical', medicalDraft.value)
    return
  }

  if (props.section === 'demographics' && demographicsForm.secondary_phones.some(item => !item.number.trim() || !item.label.trim())) {
    toast.add({ title: t('patients.secondaryPhoneRequired'), color: 'error' })
    return
  }

  isSubmitting.value = true

  try {
    let updateData: Partial<PatientExtendedUpdate> | EmergencyContact | LegalGuardian | null = {}
    let endpoint = `/api/v1/patients/${props.patient.id}/extended`
    let method: 'put' | 'del' = 'put'

    if (props.section === 'demographics') {
      updateData = changedFields(demographicsPayload(), openedWith ?? {})
    } else if (props.section === 'emergency') {
      endpoint = `/api/v1/patients_clinical/patients/${props.patient.id}/emergency-contact`
      if (emergencyForm.value) {
        updateData = emergencyForm.value
      } else {
        // Nothing loaded is not "removed": a failed GET reads the same (#1064).
        if (!props.patient.emergency_contact) return closeModal()
        method = 'del'
        updateData = null
      }
    } else if (props.section === 'guardian') {
      endpoint = `/api/v1/patients_clinical/patients/${props.patient.id}/legal-guardian`
      if (removeGuardian) {
        method = 'del'
        updateData = null
      } else {
        updateData = guardianForm.value
      }
    } else if (props.section === 'billing') {
      const billingAddress = addressPayload(billingForm.billing_address)
      updateData = {
        billing_name: billingForm.billing_name || null,
        billing_tax_id: billingForm.billing_tax_id || null,
        billing_email: billingForm.billing_email || null,
        billing_address: billingAddress
      }
    }

    if (method === 'del') {
      try {
        await api.del(endpoint, { errorToast: false })
      } catch (e: unknown) {
        // Emergency/guardian may not exist yet — delete 404 is harmless.
        const err = e as { statusCode?: number }
        if (err.statusCode !== 404) throw e
      }
    } else {
      // Failures are toasted by the catch below — keep single-toast.
      await api.put(endpoint, updateData as Record<string, unknown>, { errorToast: false })
    }

    toast.add({
      title: t('common.success'),
      description: t('patients.updated'),
      color: 'success'
    })

    closeModal()
    // Emit after close to avoid reactive loop during refresh
    await nextTick()
    emit('save', props.section, (updateData ?? {}) as Record<string, unknown>)
  } catch (error: unknown) {
    const failure = error as { statusCode?: number, data?: { detail?: unknown } }
    if (props.section === 'guardian' && failure.statusCode === 422) {
      const { fields, general } = guardianServerErrors(failure.data?.detail)
      guardianError.value = general
      guardianEditor.value?.showServerErrors(fields)
      return
    }
    toast.add({
      title: t('common.error'),
      description: errorMessage(error, t('common.serverError')),
      color: 'error'
    })
  } finally {
    isSubmitting.value = false
  }
}

const billingPlaceholders = computed(() => {
  const p = props.patient
  // The invoice falls back to the whole address, never individual lines.
  const address = addressPayload(billingForm.billing_address) ? undefined : p.address
  const fullName = [p.first_name, p.last_name].filter(Boolean).join(' ').trim()
  const taxId = p.national_id && p.national_id_type !== 'passport'
    ? p.national_id
    : 'NIF/CIF'
  return {
    name: fullName || t('patients.billingNamePlaceholder'),
    taxId,
    email: p.email || undefined,
    street: address?.street || undefined,
    city: address?.city || undefined,
    postalCode: address?.postal_code || undefined,
    province: address?.province || undefined,
    country: address?.country || undefined
  }
})

const canSave = computed(() => {
  if (props.section === 'guardian') return guardianEditor.value?.canSave ?? false
  if (props.section === 'medical') return medicalDraft.value !== null
  if (props.section === 'demographics') {
    return demographicsForm.first_name && demographicsForm.last_name
  }
  return true
})
</script>

<template>
  <UModal
    :open="open"
    @update:open="emit('update:open', $event)"
  >
    <template #content>
      <UCard :ui="{ root: 'w-full max-w-2xl', body: 'overflow-visible' }">
        <template #header>
          <div class="flex items-center justify-between">
            <h2 class="text-h1 text-default">
              {{ modalTitle }}
            </h2>
            <UButton
              variant="ghost"
              color="neutral"
              icon="i-lucide-x"
              size="sm"
              :aria-label="t('common.close', 'Cerrar')"
              @click="closeModal"
            />
          </div>
        </template>

        <!-- Demographics Form -->
        <div
          v-if="section === 'demographics'"
          class="space-y-4 max-h-[65vh] overflow-y-auto pe-1"
        >
          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <UFormField
              :label="t('patients.firstName')"
              required
            >
              <UInput
                v-model="demographicsForm.first_name"
                required
              />
            </UFormField>
            <UFormField
              :label="t('patients.lastName')"
              required
            >
              <UInput
                v-model="demographicsForm.last_name"
                required
              />
            </UFormField>
            <UFormField :label="t('patients.phone')">
              <UInput
                v-model="demographicsForm.phone"
                type="tel"
              />
            </UFormField>
            <UFormField :label="t('patients.email')">
              <UInput
                v-model="demographicsForm.email"
                type="email"
              />
            </UFormField>
            <!-- Full row: rows inside the 2-column grid shuffled the fields. -->
            <div class="md:col-span-2 space-y-2">
              <div
                v-for="(item, idx) in demographicsForm.secondary_phones"
                :key="idx"
                class="flex gap-2"
              >
                <UInput
                  v-model="item.label"
                  class="w-40 shrink-0"
                  :placeholder="t('patients.secondaryPhoneLabel')"
                />
                <UInput
                  v-model="item.number"
                  class="flex-1"
                  type="tel"
                  :placeholder="t('patients.secondaryPhoneNumber')"
                />
                <UButton
                  color="neutral"
                  variant="ghost"
                  icon="i-lucide-trash-2"
                  :aria-label="t('patients.removeSecondaryPhone')"
                  @click="demographicsForm.secondary_phones.splice(idx, 1)"
                />
              </div>
              <UButton
                color="neutral"
                variant="soft"
                size="sm"
                icon="i-lucide-plus"
                @click="demographicsForm.secondary_phones.push({ number: '', label: '' })"
              >
                {{ t('patients.addSecondaryPhone') }}
              </UButton>
            </div>
            <UFormField :label="t('patients.dateOfBirth')">
              <UInput
                v-model="demographicsForm.date_of_birth"
                type="date"
              />
            </UFormField>
            <UFormField :label="t('patients.gender.label')">
              <USelect
                v-model="demographicsForm.gender"
                class="w-full"
                :items="genderOptions"
                value-key="value"
                label-key="label"
                :placeholder="t('patients.gender.select')"
              />
            </UFormField>
            <UFormField :label="t('patients.nationalIdType')">
              <USelect
                v-model="demographicsForm.national_id_type"
                class="w-full"
                :items="nationalIdTypeOptions"
                value-key="value"
                label-key="label"
              />
            </UFormField>
            <UFormField :label="t('patients.nationalId')">
              <UInput v-model="demographicsForm.national_id" />
            </UFormField>
            <UFormField :label="t('patients.profession')">
              <UInput v-model="demographicsForm.profession" />
            </UFormField>
            <UFormField :label="t('patients.workplace')">
              <UInput v-model="demographicsForm.workplace" />
            </UFormField>
          </div>
          <div>
            <h4 class="text-sm font-medium text-muted mb-3">
              {{ t('patients.contactInfo.address') }}
            </h4>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div class="md:col-span-2">
                <UFormField :label="t('invoice.street')">
                  <UInput
                    v-model="demographicsForm.address.street"
                    autocomplete="street-address"
                  />
                </UFormField>
              </div>
              <UFormField :label="t('invoice.city')">
                <UInput
                  v-model="demographicsForm.address.city"
                  autocomplete="address-level2"
                />
              </UFormField>
              <UFormField :label="t('invoice.postalCode')">
                <UInput
                  v-model="demographicsForm.address.postal_code"
                  autocomplete="postal-code"
                />
              </UFormField>
              <UFormField :label="t('invoice.province')">
                <UInput
                  v-model="demographicsForm.address.province"
                  autocomplete="address-level1"
                />
              </UFormField>
              <UFormField :label="t('invoice.country')">
                <UInput
                  v-model="demographicsForm.address.country"
                  autocomplete="country"
                />
              </UFormField>
            </div>
          </div>
          <UFormField :label="t('patients.notes')">
            <UTextarea
              v-model="demographicsForm.notes"
              :rows="3"
            />
          </UFormField>
          <UFormField
            :label="t('patients.doNotContact.label')"
            :hint="t('patients.doNotContact.hint')"
          >
            <USwitch v-model="demographicsForm.do_not_contact" />
          </UFormField>
        </div>

        <!-- Emergency Contact Form -->
        <div
          v-else-if="section === 'emergency'"
          class="space-y-4 max-h-[65vh] overflow-y-auto pe-1"
        >
          <EmergencyContactForm v-model="emergencyForm" />
        </div>

        <!-- Legal Guardian Form -->
        <div
          v-else-if="section === 'guardian'"
          class="space-y-4 max-h-[calc(100dvh-16rem)] sm:max-h-[65vh] overflow-y-auto pe-1"
        >
          <p
            v-if="guardianError"
            role="alert"
            class="text-sm text-error"
          >
            {{ t('patients.legalGuardian.errors.general') }}
          </p>
          <LegalGuardianForm
            ref="guardianEditor"
            v-model="guardianForm"
            :busy="isSubmitting"
            :exclude-patient-id="patient?.id"
            @remove="handleSave(true)"
          />
        </div>

        <!-- Billing Form -->
        <div
          v-else-if="section === 'billing'"
          class="space-y-4 max-h-[65vh] overflow-y-auto pe-1"
        >
          <p class="text-caption text-subtle">
            {{ t('patients.billingOverrideHelp') }}
          </p>
          <div
            v-if="billingGuardian && !guardianCopied"
            class="rounded-lg border border-default bg-elevated p-3 flex flex-wrap items-center justify-between gap-3"
          >
            <div class="text-sm">
              <strong>{{ t('patients.guardianBilling.guardian') }}:</strong> {{ billingGuardian.name }}
              <p v-if="guardianCopyAvailable">
                {{ t('patients.guardianBilling.copyHelp') }}
              </p>
              <p v-else>
                {{ t('patients.guardianBilling.missingId') }}
                <button
                  type="button"
                  class="text-primary font-semibold underline"
                  @click="emit('editGuardian')"
                >
                  {{ t('patients.guardianBilling.editGuardian') }}
                </button>
              </p>
            </div>
            <UButton
              :disabled="!guardianCopyAvailable"
              :aria-disabled="!guardianCopyAvailable"
              @click="requestGuardianCopy"
            >
              {{ t('patients.guardianBilling.use') }}
            </UButton>
          </div>
          <div
            v-if="guardianCopied"
            role="status"
            class="rounded-lg border border-success/40 bg-success/10 p-3 text-default"
          >
            {{ t('patients.guardianBilling.copied') }}
          </div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <UFormField :label="t('patients.billingName')">
              <UInput
                v-model="billingForm.billing_name"
                :ui="{ base: guardianCopied ? 'bg-primary/10' : '' }"
                :placeholder="billingPlaceholders.name"
              />
            </UFormField>
            <UFormField :label="t('patients.billingTaxId')">
              <UInput
                v-model="billingForm.billing_tax_id"
                :ui="{ base: guardianCopied ? 'bg-primary/10' : '' }"
                :placeholder="billingPlaceholders.taxId"
              />
            </UFormField>
            <UFormField :label="t('patients.billingEmail')">
              <UInput
                v-model="billingForm.billing_email"
                :ui="{ base: guardianCopied ? (patient.legal_guardian?.email ? 'bg-primary/10' : 'bg-warning/10 ring-1 ring-warning/40') : '' }"
                type="email"
                :placeholder="billingPlaceholders.email"
              />
              <p
                v-if="guardianCopied && !patient.legal_guardian?.email && !billingForm.billing_email"
                class="text-sm text-warning"
              >
                {{ t('patients.guardianBilling.noEmail') }}
              </p>
            </UFormField>
          </div>
          <div class="mt-4">
            <h4 class="text-sm font-medium text-muted mb-3">
              {{ t('patients.billingAddress') }}
            </h4>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div class="md:col-span-2">
                <UFormField :label="guardianCopied ? t('patients.guardianBilling.street') : t('invoice.street')">
                  <UInput
                    v-model="billingForm.billing_address.street"
                    :ui="{ base: guardianCopied && patient.legal_guardian?.address ? 'bg-primary/10' : '' }"
                    :placeholder="billingPlaceholders.street"
                  />
                </UFormField>
              </div>
              <UFormField :label="t('invoice.city')">
                <UInput
                  v-model="billingForm.billing_address.city"
                  :ui="{ base: guardianCopied && patient.legal_guardian?.address && !billingForm.billing_address.city ? 'bg-warning/10 ring-1 ring-warning/40' : '' }"
                  :placeholder="billingPlaceholders.city"
                />
              </UFormField>
              <UFormField :label="t('invoice.postalCode')">
                <UInput
                  v-model="billingForm.billing_address.postal_code"
                  :ui="{ base: guardianCopied && patient.legal_guardian?.address && !billingForm.billing_address.postal_code ? 'bg-warning/10 ring-1 ring-warning/40' : '' }"
                  :placeholder="billingPlaceholders.postalCode"
                />
              </UFormField>
              <UFormField :label="t('invoice.province')">
                <UInput
                  v-model="billingForm.billing_address.province"
                  :placeholder="billingPlaceholders.province"
                />
              </UFormField>
              <UFormField :label="t('invoice.country')">
                <UInput
                  v-model="billingForm.billing_address.country"
                  :placeholder="billingPlaceholders.country"
                />
              </UFormField>
            </div>
            <p
              v-if="guardianCopied && !patient.legal_guardian?.address"
              class="mt-3 text-sm text-muted"
            >
              {{ t('patients.guardianBilling.noAddress') }}
            </p>
            <div
              v-if="guardianCopied && patient.legal_guardian?.address"
              class="mt-3 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm text-default"
            >
              {{ t('patients.guardianBilling.addressHelp') }}
              <button
                v-if="patient.address?.city || patient.address?.postal_code"
                type="button"
                class="font-semibold text-primary underline"
                @click="usePatientAddress"
              >
                {{ t('patients.guardianBilling.usePatientAddress') }}
              </button>
            </div>
          </div>
          <UModal
            v-if="confirmGuardianCopy"
            v-model:open="confirmGuardianCopy"
            :title="t('patients.guardianBilling.confirmTitle')"
          >
            <template #content>
              <div
                role="alertdialog"
                aria-modal="true"
                :aria-label="t('patients.guardianBilling.confirmTitle')"
                class="rounded-lg border border-default bg-default p-4 shadow-lg space-y-3"
              >
                <h3 class="font-semibold">
                  {{ t('patients.guardianBilling.confirmTitle') }}
                </h3>
                <p>{{ t('patients.guardianBilling.current') }}<br>{{ billingForm.billing_name }} · {{ billingForm.billing_tax_id }}<br>{{ billingForm.billing_email }}<br>{{ Object.values(billingForm.billing_address).filter(Boolean).join(', ') }}</p>
                <p>{{ t('patients.guardianBilling.replacement') }}<br>{{ patient.legal_guardian?.name }} · {{ patient.legal_guardian?.dni }}<br>{{ patient.legal_guardian?.email }}<br>{{ patient.legal_guardian?.address }}</p>
                <p class="text-sm text-muted">
                  {{ t('patients.guardianBilling.confirmHelp') }}
                </p>
                <div class="flex gap-2 justify-end">
                  <UButton
                    variant="outline"
                    @click="confirmGuardianCopy = false"
                  >
                    {{ t('patients.guardianBilling.keep') }}
                  </UButton><UButton @click="copyGuardian">
                    {{ t('patients.guardianBilling.replace') }}
                  </UButton>
                </div>
              </div>
            </template>
          </UModal>
        </div>

        <!-- Medical History Form -->
        <div
          v-else-if="section === 'medical'"
          class="max-h-[65vh] overflow-y-auto pe-1"
        >
          <MedicalHistoryForm
            v-if="medicalDraft"
            v-model="medicalDraft"
            hide-actions
          />
          <UAlert
            v-else-if="medicalHistoryError"
            color="error"
            variant="subtle"
            :title="medicalHistoryError"
          />
          <USkeleton
            v-else
            class="h-40 w-full"
          />
        </div>

        <template #footer>
          <button
            v-if="section === 'guardian' && !canSave && !isSubmitting && guardianEditor?.needsReview"
            type="button"
            data-test="guardian-review"
            class="mb-2 text-left text-sm text-muted hover:underline"
            @click="guardianEditor.reviewFields()"
          >
            {{ t('patients.legalGuardian.saveHelp') }}
          </button>
          <div class="flex justify-end gap-3">
            <UButton
              variant="outline"
              color="neutral"
              @click="closeModal"
            >
              {{ t('common.cancel') }}
            </UButton>
            <UButton
              :loading="isSubmitting || isSavingMedical"
              :disabled="!canSave"
              :aria-disabled="!canSave"
              :class="{ 'opacity-50': section === 'guardian' && !canSave }"
              @click="handleSave()"
            >
              {{ t('common.save') }}
            </UButton>
          </div>
        </template>
      </UCard>
    </template>
  </UModal>
</template>
