<script setup lang="ts">
import type { ApiResponse, LegalGuardian } from '~~/app/types'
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
}

const props = withDefaults(defineProps<Props>(), {
  readonly: false,
  excludePatientId: undefined
})

const emit = defineEmits<{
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

// Local state
const localGuardian = ref<LegalGuardian>({ ...emptyGuardian })
const hasGuardian = ref(!!props.modelValue)
const isUpdatingFromProps = ref(false)

// Lookup state
const lookupQuery = ref('')
const lookupResults = ref<GuardianCandidateSummary[]>([])
const lookupOpen = ref(false)
const lookupLoading = ref(false)
const lookupSearched = ref(false)
const activeIndex = ref(-1)
const copiedFromName = ref<string | null>(null)
const pendingCandidate = ref<GuardianCandidateSummary | null>(null)
const lookupListboxId = useId()
let debounceTimer: ReturnType<typeof setTimeout> | null = null
let lookupGeneration = 0

// Initialize from props
watch(() => props.modelValue, (newVal) => {
  isUpdatingFromProps.value = true
  if (newVal) {
    localGuardian.value = { ...newVal }
    hasGuardian.value = true
  } else {
    localGuardian.value = { ...emptyGuardian }
    hasGuardian.value = false
  }
  nextTick(() => {
    isUpdatingFromProps.value = false
  })
}, { immediate: true })

// Watch local changes and emit (skip if update came from props)
watch([hasGuardian, localGuardian], () => {
  if (isUpdatingFromProps.value) return
  // Incomplete edits go up too: the API refuses them, where holding them
  // back saved the previous value, or deleted, with a success toast (#1064).
  emit('update:modelValue', hasGuardian.value ? { ...localGuardian.value } : null)
}, { deep: true })

onBeforeUnmount(() => {
  if (debounceTimer) clearTimeout(debounceTimer)
})

function hasExistingGuardianData(): boolean {
  if (!hasGuardian.value) return false
  const g = localGuardian.value
  return Boolean(
    g.name?.trim()
    || g.dni?.trim()
    || g.phone?.trim()
    || g.email?.trim()
    || g.address?.trim()
  )
}

watch(lookupQuery, (raw) => {
  if (debounceTimer) clearTimeout(debounceTimer)
  const q = raw.trim()
  activeIndex.value = -1
  if (q.length < 2) {
    lookupGeneration++
    lookupResults.value = []
    lookupOpen.value = false
    lookupSearched.value = false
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
    lookupSearched.value = true
  } finally {
    if (current === lookupGeneration) lookupLoading.value = false
  }
}

function requestSelectCandidate(candidate: GuardianCandidateSummary) {
  lookupOpen.value = false
  if (hasExistingGuardianData()) {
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
  lookupLoading.value = true
  try {
    const response = await api.get<ApiResponse<GuardianCandidateDetail>>(
      `/api/v1/patients_clinical/legal-guardian-candidates/${candidate.source}/${candidate.source_id}`
    )
    const detail = response.data
    if (!detail) return
    hasGuardian.value = true
    localGuardian.value = {
      ...localGuardian.value,
      name: detail.name,
      dni: detail.dni ?? undefined,
      phone: detail.phone ?? '',
      email: detail.email ?? undefined,
      address: detail.address ?? undefined
    }
    copiedFromName.value = detail.name
    lookupQuery.value = ''
    lookupResults.value = []
    lookupOpen.value = false
    lookupSearched.value = false
  } finally {
    lookupLoading.value = false
  }
}

function onLookupFocus() {
  if (lookupResults.value.length > 0 || lookupSearched.value) {
    lookupOpen.value = true
  }
}

function onLookupKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    lookupOpen.value = false
    return
  }
  if (!lookupOpen.value || lookupResults.value.length === 0) return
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

function clearGuardian() {
  localGuardian.value = { ...emptyGuardian }
  hasGuardian.value = false
  copiedFromName.value = null
  pendingCandidate.value = null
}
</script>

<template>
  <div class="legal-guardian-form">
    <div
      v-if="!readonly"
      class="flex items-center gap-2 mb-4"
    >
      <UCheckbox
        v-model="hasGuardian"
        :label="t('patients.legalGuardian.hasGuardian')"
      />
    </div>

    <div
      v-if="canLookup"
      class="mb-4 space-y-2"
    >
      <UFormField :label="t('patients.legalGuardian.lookup.label')">
        <div>
          <UInput
            v-model="lookupQuery"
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
              {{ t('patients.legalGuardian.lookup.noResults') }}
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

      <p
        v-if="copiedFromName"
        role="status"
        class="rounded-md border border-primary/30 bg-primary/10 px-3 py-2 text-sm text-default"
      >
        {{ t('patients.legalGuardian.lookup.copiedFrom', { name: copiedFromName }) }}
      </p>
    </div>

    <div
      v-if="hasGuardian"
      class="space-y-4"
    >
      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <UFormField
          :label="t('patients.legalGuardian.name')"
          required
        >
          <template v-if="readonly">
            <p class="text-default">
              {{ localGuardian.name || '-' }}
            </p>
          </template>
          <template v-else>
            <UInput
              v-model="localGuardian.name"
              :placeholder="t('patients.legalGuardian.namePlaceholder')"
            />
          </template>
        </UFormField>

        <UFormField :label="t('patients.legalGuardian.relationship')">
          <template v-if="readonly">
            <p class="text-default">
              {{ getRelationshipLabel(localGuardian.relationship) }}
            </p>
          </template>
          <template v-else>
            <USelect
              v-model="localGuardian.relationship"
              :items="relationshipOptions"
              value-key="value"
              label-key="label"
              :placeholder="t('patients.legalGuardian.relationshipPlaceholder')"
            />
          </template>
        </UFormField>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <UFormField :label="t('patients.legalGuardian.dni')">
          <template v-if="readonly">
            <p class="text-default">
              {{ localGuardian.dni || '-' }}
            </p>
          </template>
          <template v-else>
            <UInput
              v-model="localGuardian.dni"
              :placeholder="t('patients.legalGuardian.dniPlaceholder')"
            />
          </template>
        </UFormField>

        <UFormField
          :label="t('patients.legalGuardian.phone')"
          required
        >
          <template v-if="readonly">
            <p class="text-default">
              <span dir="ltr">{{ localGuardian.phone || '-' }}</span>
            </p>
          </template>
          <template v-else>
            <UInput
              v-model="localGuardian.phone"
              type="tel"
              :placeholder="t('patients.legalGuardian.phonePlaceholder')"
            />
          </template>
        </UFormField>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <UFormField :label="t('patients.legalGuardian.email')">
          <template v-if="readonly">
            <p class="text-default">
              {{ localGuardian.email || '-' }}
            </p>
          </template>
          <template v-else>
            <UInput
              v-model="localGuardian.email"
              type="email"
              :placeholder="t('patients.legalGuardian.emailPlaceholder')"
            />
          </template>
        </UFormField>

        <UFormField :label="t('patients.legalGuardian.address')">
          <template v-if="readonly">
            <p class="text-default">
              {{ localGuardian.address || '-' }}
            </p>
          </template>
          <template v-else>
            <UInput
              v-model="localGuardian.address"
              :placeholder="t('patients.legalGuardian.addressPlaceholder')"
            />
          </template>
        </UFormField>
      </div>

      <UFormField :label="t('patients.legalGuardian.notes')">
        <template v-if="readonly">
          <p class="text-default whitespace-pre-wrap">
            {{ localGuardian.notes || '-' }}
          </p>
        </template>
        <template v-else>
          <UTextarea
            v-model="localGuardian.notes"
            :placeholder="t('patients.legalGuardian.notesPlaceholder')"
            :rows="2"
          />
        </template>
      </UFormField>

      <UButton
        v-if="!readonly && hasGuardian"
        variant="outline"
        color="error"
        size="sm"
        icon="i-lucide-trash-2"
        @click="clearGuardian"
      >
        {{ t('patients.legalGuardian.remove') }}
      </UButton>
    </div>

    <div
      v-else
      class="text-subtle italic"
    >
      {{ t('patients.legalGuardian.noGuardian') }}
    </div>
  </div>
</template>
