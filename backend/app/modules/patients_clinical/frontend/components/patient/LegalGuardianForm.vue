<script setup lang="ts">
import type { ApiResponse, LegalGuardian } from '~~/app/types'
import { classifyGuardianQuery, isEmptyGuardian, validateGuardian } from '~/utils/legalGuardian'
import type { GuardianErrors, GuardianField } from '~/utils/legalGuardian'
import { PERMISSIONS } from '~~/app/config/permissions'

interface GuardianCandidateSummary {
  source: 'patient' | 'guardian'
  source_id: string
  name: string
  dni_masked?: string | null
  phone?: string | null
}

interface GuardianCandidateDetail {
  source: 'patient' | 'guardian'
  source_id: string
  name: string
  dni?: string | null
  phone?: string | null
  email?: string | null
  address?: string | null
}

interface Props {
  modelValue: LegalGuardian | null | undefined
  readonly?: boolean
  excludePatientId?: string
  busy?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  readonly: false,
  excludePatientId: undefined
})

const emit = defineEmits<{
  'remove': []
  'update:modelValue': [value: LegalGuardian | null]
}>()

const { t } = useI18n()
const api = useApi()
const { can } = usePermissions()

const canLookup = computed(() =>
  !props.readonly
  && can(PERMISSIONS.emergencyContact.write)
  && can(PERMISSIONS.emergencyContact.read)
  && can(PERMISSIONS.patients.read)
)

// Default empty guardian
const emptyGuardian: LegalGuardian = {
  name: '',
  relationship: 'parent',
  dni: undefined,
  phone: '',
  email: undefined,
  address: undefined,
  notes: undefined
}

const localGuardian = ref<LegalGuardian>({ ...emptyGuardian, ...props.modelValue })
const registeredName = ref(props.modelValue?.name)
const registered = computed(() => registeredName.value !== undefined)
const searching = ref(!props.modelValue && !props.readonly)
const hasDraft = computed(() => registered.value || !isEmptyGuardian(localGuardian.value))
const editing = computed(() => !props.readonly && !searching.value)
const confirmingRemoval = ref(false)
const missingPhone = ref(false)
const incompleteDni = ref(false)
const failedLookup = ref(false)
const copying = ref(false)
const form = ref<HTMLElement>()
const serverErrors = ref<GuardianErrors>({})
const touched = ref(new Set<GuardianField>())
const errors = computed(() => validateGuardian(localGuardian.value))

function fieldError(field: GuardianField) {
  const key = serverErrors.value[field] ?? (touched.value.has(field) ? errors.value[field] : undefined)
  if (key) return t('patients.legalGuardian.errors.' + key)
  if (field === 'dni' && incompleteDni.value) return t('patients.legalGuardian.incompleteDni')
  return undefined
}

async function focusField(field?: GuardianField | 'lookup-input') {
  await nextTick()
  const input = form.value?.querySelector<HTMLElement>(field
    ? `[data-test="guardian-${field}"]`
    : '[aria-invalid="true"]')
  input?.focus()
  input?.scrollIntoView?.({ block: 'nearest' })
}

function showServerErrors(fields: GuardianErrors) {
  serverErrors.value = fields
  searching.value = false
  void focusField()
}

function reviewFields() {
  for (const field of Object.keys(errors.value)) touched.value.add(field as GuardianField)
  searching.value = false
  void focusField()
}

defineExpose({
  showServerErrors,
  reviewFields,
  needsReview: computed(() => !copying.value && !confirmingRemoval.value && !pendingCandidate.value),
  canSave: computed(() => !copying.value && !confirmingRemoval.value && !pendingCandidate.value
    && !Object.values(serverErrors.value).some(Boolean)
    && (!Object.keys(errors.value).length || (!registered.value && isEmptyGuardian(localGuardian.value))))
})

// Lookup state
const lookupQuery = ref('')
const query = computed(() => classifyGuardianQuery(lookupQuery.value))
const lookupResults = ref<GuardianCandidateSummary[]>([])
const lookupOpen = ref(false)
const lookupLoading = ref(false)
const lookupSearched = ref(false)
const activeIndex = ref(-1)
const copiedFromName = ref<string | null>(null)
const pendingCandidate = ref<GuardianCandidateSummary | null>(null)
const noMatches = computed(() => lookupOpen.value && lookupSearched.value
  && !lookupResults.value.length && !lookupLoading.value && !pendingCandidate.value)
const lookupListboxId = useId()
let debounceTimer: ReturnType<typeof setTimeout> | null = null
let lookupGeneration = 0

// Keep a draft while switching between search and editing.
watch(() => props.modelValue, (value) => {
  if (value === localGuardian.value) return
  localGuardian.value = { ...emptyGuardian, ...value }
  registeredName.value = value?.name
  searching.value = !value && !props.readonly
  resetFeedback()
}, { flush: 'sync' })

function resetFeedback() {
  touched.value.clear()
  serverErrors.value = {}
  missingPhone.value = false
  incompleteDni.value = false
  confirmingRemoval.value = false
  copiedFromName.value = null
}

function editField(field: GuardianField, value: string) {
  localGuardian.value[field] = value
  touched.value.add(field)
  serverErrors.value[field] = undefined
  if (field === 'dni') incompleteDni.value = false
  if (field === 'phone') missingPhone.value = false
  emit('update:modelValue', localGuardian.value)
}

function searchAgain() {
  searching.value = true
  confirmingRemoval.value = false
  void focusField('lookup-input')
}

/** Leave the search without touching the draft. */
function backToDraft() {
  searching.value = false
  lookupQuery.value = ''
  void focusField('name')
}

function addGuardian(prefill: boolean) {
  const { field, value } = query.value
  const incomplete = 'incomplete' in query.value
  searching.value = false
  lookupQuery.value = ''
  if (hasDraft.value) {
    // A new person starts blank: keeping the draft would save the new name
    // with the previous guardian's ID number, phone and address.
    resetFeedback()
    localGuardian.value = { ...emptyGuardian }
    emit('update:modelValue', localGuardian.value)
  }
  if (prefill && field) {
    editField(field, value)
    incompleteDni.value = !!incomplete
  }
  void focusField('name')
}

onBeforeUnmount(() => {
  if (debounceTimer) clearTimeout(debounceTimer)
  lookupGeneration++
})

watch(lookupQuery, (raw) => {
  if (debounceTimer) clearTimeout(debounceTimer)
  const q = raw.trim()
  lookupGeneration++
  failedLookup.value = false
  lookupResults.value = []
  lookupSearched.value = false
  activeIndex.value = -1
  if (q.length < 2) {
    lookupOpen.value = false
    lookupLoading.value = false
    return
  }
  lookupLoading.value = true
  lookupOpen.value = true
  debounceTimer = setTimeout(() => {
    void runLookup(q)
  }, 250)
})

async function runLookup(q: string) {
  const current = ++lookupGeneration
  try {
    const params: Record<string, string> = { q }
    if (props.excludePatientId) params.exclude_patient_id = props.excludePatientId
    const response = await api.get<ApiResponse<GuardianCandidateSummary[]>>(
      '/api/v1/patients_clinical/legal-guardian-candidates',
      { query: params }
    )
    if (current !== lookupGeneration) return
    lookupResults.value = response.data ?? []
    lookupSearched.value = true
    lookupOpen.value = true
    activeIndex.value = lookupResults.value.length > 0 ? 0 : -1
  } catch {
    if (current !== lookupGeneration) return
    lookupResults.value = []
    failedLookup.value = true
  } finally {
    if (current === lookupGeneration) lookupLoading.value = false
  }
}

function requestSelectCandidate(candidate: GuardianCandidateSummary) {
  if (copying.value || props.busy || pendingCandidate.value) return
  lookupOpen.value = false
  if (hasDraft.value) {
    pendingCandidate.value = candidate
    return
  }
  void applyCandidate(candidate)
}

function cancelReplace() {
  pendingCandidate.value = null
}

async function confirmReplace() {
  const candidate = pendingCandidate.value
  pendingCandidate.value = null
  if (candidate) await applyCandidate(candidate)
}

async function applyCandidate(candidate: GuardianCandidateSummary) {
  if (debounceTimer) clearTimeout(debounceTimer)
  lookupGeneration++
  copying.value = true
  lookupSearched.value = false
  lookupResults.value = []
  try {
    const response = await api.get<ApiResponse<GuardianCandidateDetail>>(
      `/api/v1/patients_clinical/legal-guardian-candidates/${candidate.source}/${candidate.source_id}`
    )
    const detail = response.data
    if (!detail) throw new Error('Missing guardian candidate')
    resetFeedback()
    searching.value = false
    localGuardian.value = {
      ...localGuardian.value,
      name: detail.name,
      dni: detail.dni ?? undefined,
      phone: detail.phone?.trim() || '',
      email: detail.email ?? undefined,
      address: detail.address ?? undefined
    }
    copiedFromName.value = detail.name
    missingPhone.value = !localGuardian.value.phone
    for (const field of Object.keys(errors.value)) touched.value.add(field as GuardianField)
    emit('update:modelValue', localGuardian.value)
    void focusField(missingPhone.value ? 'phone' : 'name')
    lookupQuery.value = ''
    lookupResults.value = []
    lookupOpen.value = false
    lookupSearched.value = false
  } catch {
    failedLookup.value = true
    lookupOpen.value = true
  } finally {
    copying.value = false
    lookupLoading.value = false
  }
}

function onLookupFocus() {
  if (lookupResults.value.length > 0 || lookupSearched.value || failedLookup.value) {
    lookupOpen.value = true
  }
}

function onLookupKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    lookupOpen.value = false
    return
  }
  if (!lookupOpen.value || pendingCandidate.value || copying.value || props.busy) return
  if (event.key === 'Enter' && noMatches.value) {
    event.preventDefault()
    addGuardian(true)
    return
  }
  if (!lookupResults.value.length) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % lookupResults.value.length
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + lookupResults.value.length) % lookupResults.value.length
  } else if (event.key === 'Enter' && activeIndex.value >= 0) {
    event.preventDefault()
    const item = lookupResults.value[activeIndex.value]
    if (item) requestSelectCandidate(item)
  }
}

// Relationship options
const relationshipOptions = computed(() => [
  { label: t('patients.legalGuardian.relationships.parent'), value: 'parent' },
  { label: t('patients.legalGuardian.relationships.grandparent'), value: 'grandparent' },
  { label: t('patients.legalGuardian.relationships.legal_tutor'), value: 'legal_tutor' },
  { label: t('patients.legalGuardian.relationships.other'), value: 'other' }
])

function getRelationshipLabel(value: string): string {
  const option = relationshipOptions.value.find(o => o.value === value)
  return option?.label || value
}
</script>

<template>
  <div
    ref="form"
    class="legal-guardian-form"
  >
    <div
      v-if="searching && canLookup"
      class="space-y-2"
    >
      <UFormField :label="t('patients.legalGuardian.lookup.label')">
        <div>
          <UInput
            v-model="lookupQuery"
            :disabled="copying || busy"
            data-test="guardian-lookup-input"
            icon="i-lucide-search"
            role="combobox"
            aria-autocomplete="list"
            :aria-expanded="lookupOpen"
            :aria-controls="lookupListboxId"
            :aria-activedescendant="activeIndex >= 0 ? `${lookupListboxId}-opt-${activeIndex}` : undefined"
            :placeholder="t('patients.legalGuardian.lookup.placeholder')"
            autocomplete="off"
            class="w-full"
            @focus="onLookupFocus"
            @keydown="onLookupKeydown"
          />

          <div
            v-if="lookupOpen"
            :id="lookupListboxId"
            role="listbox"
            class="mt-1 w-full rounded-md border border-default bg-default shadow-sm max-h-60 overflow-y-auto"
          >
            <p
              v-if="lookupLoading"
              class="px-3 py-2 text-sm text-muted"
            >
              {{ t('patients.legalGuardian.lookup.searching') }}
            </p>
            <p
              v-else-if="lookupSearched && lookupResults.length === 0"
              class="px-3 py-2 text-sm text-muted"
            >
              {{ t('patients.legalGuardian.lookup.noResults', { query: query.value }) }}
            </p>
            <p
              v-else-if="failedLookup"
              class="p-3 text-sm text-error"
              role="alert"
            >
              {{ t('patients.legalGuardian.lookup.failed') }}
            </p>
            <button
              v-for="(item, idx) in lookupResults"
              v-else
              :id="`${lookupListboxId}-opt-${idx}`"
              :key="`${item.source}-${item.source_id}`"
              type="button"
              role="option"
              :aria-selected="idx === activeIndex"
              class="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-sm hover:bg-elevated focus:outline-none"
              :class="idx === activeIndex ? 'bg-elevated' : ''"
              @mousedown.prevent
              @click="requestSelectCandidate(item)"
            >
              <div class="min-w-0">
                <p class="font-medium text-default truncate">
                  {{ item.name }}
                </p>
                <p class="text-xs text-muted truncate">
                  <span v-if="item.dni_masked">{{ item.dni_masked }}</span>
                  <span v-if="item.dni_masked && item.phone"> · </span>
                  <span
                    v-if="item.phone"
                    dir="ltr"
                  >{{ item.phone }}</span>
                </p>
              </div>
              <UBadge
                color="neutral"
                variant="subtle"
                size="xs"
              >
                {{ item.source === 'patient' ? t('patients.legalGuardian.lookup.sourcePatient') : t('patients.legalGuardian.lookup.sourceGuardian') }}
              </UBadge>
            </button>
          </div>
        </div>
      </UFormField>

      <div
        v-if="pendingCandidate"
        role="alertdialog"
        aria-modal="false"
        class="rounded-md border border-warning/40 bg-warning/10 p-3 space-y-2"
      >
        <p class="text-sm font-medium text-default">
          {{ t('patients.legalGuardian.lookup.confirmTitle') }}
        </p>
        <p class="text-sm text-muted">
          {{ t('patients.legalGuardian.lookup.confirmBody', { name: pendingCandidate.name }) }}
        </p>
        <div class="flex flex-wrap gap-2">
          <UButton
            size="xs"
            color="warning"
            data-test="guardian-lookup-confirm"
            @click="confirmReplace"
          >
            {{ t('patients.legalGuardian.lookup.confirmAction') }}
          </UButton>
          <UButton
            size="xs"
            color="neutral"
            variant="outline"
            data-test="guardian-lookup-cancel"
            @click="cancelReplace"
          >
            {{ t('patients.legalGuardian.lookup.cancelAction') }}
          </UButton>
        </div>
      </div>
    </div>

    <div
      v-if="searching"
      class="space-y-4"
    >
      <template v-if="canLookup">
        <UButton
          v-if="noMatches"
          data-test="guardian-prefill"
          block
          variant="soft"
          icon="i-lucide-plus"
          class="rounded-t-none text-left break-all"
          :disabled="busy"
          @click="addGuardian(true)"
        >
          {{ query.field ? t('patients.legalGuardian.lookup.add.' + query.field, { value: query.value }) : t('patients.legalGuardian.add') }}
        </UButton>
        <p
          v-else
          class="mt-1 text-sm text-muted"
        >
          {{ t('patients.legalGuardian.lookup.help') }}
        </p>
        <p
          v-if="!noMatches"
          class="text-center text-sm text-muted"
        >
          {{ t('patients.legalGuardian.or') }}
        </p>
      </template>
      <UButton
        v-if="!canLookup || !noMatches"
        data-test="guardian-add"
        block
        variant="soft"
        icon="i-lucide-plus"
        class="border border-dashed border-primary py-3 font-semibold"
        :disabled="busy || copying || !!pendingCandidate"
        @click="addGuardian(false)"
      >
        {{ t('patients.legalGuardian.add') }}
      </UButton>
      <UButton
        v-if="hasDraft"
        data-test="guardian-back"
        block
        color="neutral"
        variant="ghost"
        icon="i-lucide-arrow-left"
        :disabled="busy || copying || !!pendingCandidate"
        @click="backToDraft"
      >
        {{ t('common.back') }}
      </UButton>
    </div>

    <div
      v-else-if="editing || (readonly && modelValue)"
      class="space-y-4"
    >
      <div
        v-if="editing"
        class="flex items-center justify-between gap-2 rounded-lg bg-primary/10 px-3 py-2 text-sm"
      >
        <span
          v-if="copiedFromName"
          role="status"
        >
          {{ t('patients.legalGuardian.lookup.copiedFrom', { name: copiedFromName }) }}
        </span>
        <span v-else>
          <strong>{{ t(registered ? 'patients.legalGuardian.registered' : 'patients.legalGuardian.new') }}</strong>
          <span v-if="!registered"> · {{ t('patients.legalGuardian.newHint') }}</span>
        </span>
        <UButton
          v-if="canLookup"
          data-test="guardian-search"
          class="shrink-0"
          variant="link"
          :disabled="busy"
          @click="searchAgain"
        >
          {{ t(registered ? 'patients.legalGuardian.change' : 'patients.legalGuardian.searchAgain') }}
        </UButton>
      </div>
      <p
        v-if="missingPhone"
        class="rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm"
        role="alert"
      >
        {{ t('patients.legalGuardian.missingPhone') }}
      </p>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <UFormField
          :label="t('patients.legalGuardian.name')"
          :error="fieldError('name')"
          required
        >
          <template v-if="readonly">
            <p class="text-default">
              {{ localGuardian.name || '-' }}
            </p>
          </template>
          <template v-else>
            <UInput
              :model-value="localGuardian.name"
              data-test="guardian-name"
              class="w-full"
              :disabled="busy"
              :aria-invalid="!!fieldError('name')"
              :placeholder="t('patients.legalGuardian.namePlaceholder')"
              @update:model-value="editField('name', $event)"
              @blur="touched.add('name')"
            />
          </template>
        </UFormField>

        <UFormField
          :label="t('patients.legalGuardian.relationship')"
          :error="fieldError('relationship')"
        >
          <template v-if="readonly">
            <p class="text-default">
              {{ getRelationshipLabel(localGuardian.relationship) }}
            </p>
          </template>
          <template v-else>
            <USelect
              :model-value="localGuardian.relationship"
              data-test="guardian-relationship"
              class="w-full"
              :disabled="busy"
              :aria-invalid="!!fieldError('relationship')"
              :items="relationshipOptions"
              value-key="value"
              label-key="label"
              :placeholder="t('patients.legalGuardian.relationshipPlaceholder')"
              @update:model-value="editField('relationship', $event)"
              @blur="touched.add('relationship')"
            />
          </template>
        </UFormField>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <UFormField
          :label="t('patients.legalGuardian.dni')"
          :error="fieldError('dni')"
        >
          <template v-if="readonly">
            <p class="text-default">
              {{ localGuardian.dni || '-' }}
            </p>
          </template>
          <template v-else>
            <UInput
              :model-value="localGuardian.dni"
              data-test="guardian-dni"
              class="w-full"
              :disabled="busy"
              :aria-invalid="!!fieldError('dni')"
              :placeholder="t('patients.legalGuardian.dniPlaceholder')"
              @update:model-value="editField('dni', $event)"
              @blur="touched.add('dni')"
            />
          </template>
        </UFormField>

        <UFormField
          :label="t('patients.legalGuardian.phone')"
          :error="fieldError('phone')"
          required
        >
          <template v-if="readonly">
            <p class="text-default">
              <span dir="ltr">{{ localGuardian.phone || '-' }}</span>
            </p>
          </template>
          <template v-else>
            <UInput
              :model-value="localGuardian.phone"
              data-test="guardian-phone"
              class="w-full"
              :disabled="busy"
              :aria-invalid="!!fieldError('phone')"
              type="tel"
              :placeholder="t('patients.legalGuardian.phonePlaceholder')"
              @update:model-value="editField('phone', $event)"
              @blur="touched.add('phone')"
            />
          </template>
        </UFormField>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <UFormField
          :label="t('patients.legalGuardian.email')"
          :error="fieldError('email')"
        >
          <template v-if="readonly">
            <p class="text-default">
              {{ localGuardian.email || '-' }}
            </p>
          </template>
          <template v-else>
            <UInput
              :model-value="localGuardian.email"
              data-test="guardian-email"
              class="w-full"
              :disabled="busy"
              :aria-invalid="!!fieldError('email')"
              type="email"
              :placeholder="t('patients.legalGuardian.emailPlaceholder')"
              @update:model-value="editField('email', $event)"
              @blur="touched.add('email')"
            />
          </template>
        </UFormField>

        <UFormField
          :label="t('patients.legalGuardian.address')"
          :error="fieldError('address')"
        >
          <template v-if="readonly">
            <p class="text-default">
              {{ localGuardian.address || '-' }}
            </p>
          </template>
          <template v-else>
            <UInput
              :model-value="localGuardian.address"
              data-test="guardian-address"
              class="w-full"
              :disabled="busy"
              :aria-invalid="!!fieldError('address')"
              :placeholder="t('patients.legalGuardian.addressPlaceholder')"
              @update:model-value="editField('address', $event)"
              @blur="touched.add('address')"
            />
          </template>
        </UFormField>
      </div>

      <UFormField
        :label="t('patients.legalGuardian.notes')"
        :error="fieldError('notes')"
      >
        <template v-if="readonly">
          <p class="text-default whitespace-pre-wrap">
            {{ localGuardian.notes || '-' }}
          </p>
        </template>
        <template v-else>
          <UTextarea
            :model-value="localGuardian.notes"
            data-test="guardian-notes"
            class="w-full"
            :disabled="busy"
            :aria-invalid="!!fieldError('notes')"
            :placeholder="t('patients.legalGuardian.notesPlaceholder')"
            :rows="2"
            @update:model-value="editField('notes', $event)"
            @blur="touched.add('notes')"
          />
        </template>
      </UFormField>

      <UButton
        v-if="editing && registered && !confirmingRemoval"
        data-test="guardian-remove"
        :disabled="busy"
        variant="outline"
        color="error"
        size="sm"
        icon="i-lucide-trash-2"
        @click="confirmingRemoval = true"
      >
        {{ t('patients.legalGuardian.remove') }}
      </UButton>
      <div
        v-if="confirmingRemoval"
        role="alertdialog"
        class="rounded-lg border border-error/30 p-3 space-y-3"
      >
        <p>{{ t('patients.legalGuardian.confirmRemove', { name: registeredName }) }}</p>
        <div class="flex gap-2">
          <UButton
            variant="outline"
            color="neutral"
            :disabled="busy"
            @click="confirmingRemoval = false"
          >
            {{ t('common.cancel') }}
          </UButton>
          <UButton
            data-test="guardian-confirm-remove"
            color="error"
            :loading="busy"
            @click="emit('remove')"
          >
            {{ t('patients.legalGuardian.remove') }}
          </UButton>
        </div>
      </div>
    </div>

    <div
      v-else
      class="text-subtle italic"
    >
      {{ t('patients.legalGuardian.noGuardian') }}
    </div>
  </div>
</template>
