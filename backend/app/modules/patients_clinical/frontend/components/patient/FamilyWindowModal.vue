<script setup lang="ts">
/**
 * FamilyWindowModal — single window to apply a legal guardian across siblings
 * and optionally create sibling + parent-child links in patient_relationships.
 *
 * Lives in the ``patients_clinical`` layer and never imports
 * ``patient_relationships``: optional module detection uses ``useModules`` /
 * ``useActiveModulesState`` and the two backend steps (A: legal-guardians/apply,
 * B: relationships/family) run sequentially as idempotent operations with
 * independent retry.
 */
import type { ApiResponse, LegalGuardian, PaginatedResponse, Patient, PatientExtended } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'
import { useActiveModulesState, useModules } from '~~/app/composables/useModules'
import { errorMessage } from '~~/app/utils/error'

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

interface FamilyGuardianSummary {
  name: string
  relationship: string
  dni_masked?: string | null
  phone: string
  email?: string | null
  address?: string | null
  matched_patient_id?: string | null
}

interface FamilyDerivedSibling {
  patient_id: string
  first_name: string
  last_name: string
  full_name: string
  date_of_birth?: string | null
  phone?: string | null
  guardian_name?: string | null
  guardian_dni_masked?: string | null
  guardian_relationship?: string | null
  match_reason: 'same_guardian_dni'
  is_suggestion: false
}

interface FamilySuggestion {
  patient_id: string
  first_name: string
  last_name: string
  full_name: string
  date_of_birth?: string | null
  phone?: string | null
  guardian_name?: string | null
  guardian_dni_masked?: string | null
  guardian_phone?: string | null
  guardian_relationship?: string | null
  match_reasons: Array<'same_phone' | 'same_address'>
  is_suggestion: true
}

interface PatientFamilyResponse {
  patient_id: string
  current_guardian?: FamilyGuardianSummary | null
  derived_siblings: FamilyDerivedSibling[]
  suggestions: FamilySuggestion[]
}

interface GuardianApplyItemResult {
  patient_id: string
  status: 'applied' | 'same' | 'has_other' | 'not_found'
  existing_guardian_name?: string | null
}

interface GuardianBulkApplyResponse {
  results: GuardianApplyItemResult[]
  applied_count: number
  same_count: number
  skipped_count: number
  not_found_count: number
}

interface FamilyRelationshipResponse {
  created: Array<{ patient_id: string, related_patient_id: string, relationship_type: string }>
  existing: Array<{ patient_id: string, related_patient_id: string, relationship_type: string }>
  rejected: Array<{ patient_id: string, related_patient_id: string, relationship_type: string, reason: string }>
  created_count: number
  existing_count: number
  rejected_count: number
}

interface ChildEntry {
  key: string
  patientId: string | null
  createdPatientId: string | null
  isOrigin: boolean
  isNew: boolean
  firstName: string
  lastName: string
  fullName: string
  dateOfBirth: string | null
  phone: string | null
  email: string | null
  address: {
    street: string
    postal_code: string
    city: string
    country: string
  } | null
  existingGuardian: {
    name: string
    dni?: string | null
    dniMasked?: string | null
    phone?: string | null
  } | null
  alreadyLinkedSibling: boolean
  excludeFromSiblings: boolean
  note: string
}

interface SuggestionEntry {
  patientId: string
  firstName: string
  lastName: string
  fullName: string
  dateOfBirth: string | null
  phone: string | null
  guardianName: string | null
  guardianDniMasked: string | null
  guardianPhone: string | null
  reasons: Array<'same_guardian_dni' | 'same_phone' | 'same_address'>
  alreadyLinkedSibling: boolean
}

const MAX_CHILDREN = 10

interface Props {
  open: boolean
  originPatient: PatientExtended
}

const props = defineProps<Props>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  'saved': []
}>()

const { t } = useI18n()
const api = useApi()
const { can } = usePermissions()
const { ensureLoaded: ensureModulesLoaded } = useModules()
const activeModules = useActiveModulesState()
const dataBus = useDataBus()

const isOpen = computed({
  get: () => props.open,
  set: (val: boolean) => {
    // Refresh the record however the result step is closed (button, X, Esc).
    if (!val && step.value === 5) emit('saved')
    emit('update:open', val)
  }
})

// Permissions & module detection
const canCreatePatient = computed(() => can(PERMISSIONS.patients.write))
const hasRelationshipsModule = computed(() =>
  Boolean(activeModules.value?.some(m => m.name === 'patient_relationships'))
)
const canWriteRelationships = computed(() =>
  hasRelationshipsModule.value && can(PERMISSIONS.patientRelationships.write)
)
const canReadRelationships = computed(() =>
  hasRelationshipsModule.value && can(PERMISSIONS.patientRelationships.read)
)

// Wizard steps: 1=Adult, 2=Children, 3=Options, 4=Summary, 5=Result
const step = ref<1 | 2 | 3 | 4 | 5>(1)
const isLoadingInitial = ref(false)

// Step 1: Adult (guardian) state
const adultMode = ref<'search' | 'new'>('search')
const adultPatientId = ref<string | null>(null)
const adultForm = ref({
  name: '',
  relationship: 'parent',
  dni: '',
  phone: '',
  email: '',
  address: '',
  notes: ''
})

// Adult lookup (FC)
const adultLookupQuery = ref('')
const adultLookupResults = ref<GuardianCandidateSummary[]>([])
const adultLookupOpen = ref(false)
const adultLookupLoading = ref(false)
const adultLookupSearched = ref(false)
let adultLookupTimer: ReturnType<typeof setTimeout> | null = null
let adultLookupGen = 0

// Step 2: Children + suggestions + new child form
const selectedChildren = ref<ChildEntry[]>([])
const rawSuggestions = ref<SuggestionEntry[]>([])
const existingSiblingIds = ref<Set<string>>(new Set())

const childSearchQuery = ref('')
const childSearchResults = ref<Patient[]>([])
const childSearchLoading = ref(false)
let childSearchTimer: ReturnType<typeof setTimeout> | null = null
let childSearchGen = 0

// New child inline form
const showNewChildForm = ref(false)
const newChildDraft = ref({
  firstName: '',
  lastName: '',
  dateOfBirth: '',
  phone: '',
  email: '',
  street: '',
  postalCode: '',
  city: ''
})
const similarPatients = ref<Patient[]>([])
const checkingSimilar = ref(false)
const similarChecked = ref(false)
const newChildError = ref<string | null>(null)
let newChildCounter = 0

// Step 3: Options
const applyGuardianOption = ref(true)
const linkSiblingsOption = ref(true)
const linkParentOption = ref(true)

// Step 4/5: Save & retry state
const isSaving = ref(false)
const saveErrorStep = ref<'children' | 'guardian' | 'relationships' | null>(null)
const saveErrorMessage = ref<string | null>(null)
const stepADone = ref(false)
const stepBDone = ref(false)
const guardianApplyResult = ref<GuardianBulkApplyResponse | null>(null)
const relationshipsResult = ref<FamilyRelationshipResponse | null>(null)

const relationshipOptions = computed(() => [
  { label: t('patients.legalGuardian.relationships.parent'), value: 'parent' },
  { label: t('patients.legalGuardian.relationships.grandparent'), value: 'grandparent' },
  { label: t('patients.legalGuardian.relationships.legal_tutor'), value: 'legal_tutor' },
  { label: t('patients.legalGuardian.relationships.other'), value: 'other' }
])

// Normalization helpers (mirror backend logic)
function normalizeDni(val?: string | null): string {
  if (!val) return ''
  return val.replace(/[\s\-.]/g, '').toUpperCase()
}

function normalizePhone(val?: string | null): string {
  if (!val) return ''
  const digits = val.replace(/\D/g, '')
  return digits.slice(-9)
}

function normalizeName(val?: string | null): string {
  if (!val) return ''
  return val
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim()
    .replace(/\s+/g, ' ')
}

function getChildGuardianStatus(
  child: ChildEntry
): 'new_child' | 'no_guardian' | 'same_guardian' | 'other_guardian' {
  if (child.isNew && !child.createdPatientId) return 'new_child'
  const ex = child.existingGuardian
  if (!ex) return 'no_guardian'

  const adultDni = normalizeDni(adultForm.value.dni)
  const exDni = normalizeDni(ex.dni)
  if (adultDni && exDni) {
    return adultDni === exDni ? 'same_guardian' : 'other_guardian'
  }
  if (adultDni && ex.dniMasked) {
    const tail = adultDni.slice(-4)
    const maskedTail = normalizeDni(ex.dniMasked.replace(/\*/g, ''))
    if (tail && maskedTail && tail === maskedTail && normalizeName(ex.name) === normalizeName(adultForm.value.name)) {
      return 'same_guardian'
    }
  }
  const exName = normalizeName(ex.name)
  const adultName = normalizeName(adultForm.value.name)
  const exPhone = normalizePhone(ex.phone)
  const adultPhone = normalizePhone(adultForm.value.phone)
  if (exName && adultName && exName === adultName && (!exPhone || !adultPhone || exPhone === adultPhone)) {
    return 'same_guardian'
  }
  return 'other_guardian'
}

// Available suggestions (exclude already-selected and adult patient)
const visibleSuggestions = computed(() => {
  const selectedIds = new Set(
    selectedChildren.value
      .map(c => c.patientId || c.createdPatientId)
      .filter((id): id is string => Boolean(id))
  )
  return rawSuggestions.value.filter(
    s => !selectedIds.has(s.patientId) && s.patientId !== adultPatientId.value && !isTheAdult(s)
  )
})

const canAddMoreChildren = computed(() => selectedChildren.value.length < MAX_CHILDREN)

// The adult chosen in step 1 can never be one of the children: it would give her a guardian
// record about herself and link her as a sibling of every child (real case, 28/12).
function isTheAdult(c: { patientId?: string | null, createdPatientId?: string | null, fullName: string, phone?: string | null, dateOfBirth?: string | null }): boolean {
  const id = c.patientId || c.createdPatientId
  if (adultPatientId.value && id && id === adultPatientId.value) return true
  // Same name and phone: a minor with the parent's own name (father and son) is not the adult.
  const minor = ageOf(c.dateOfBirth)
  if (minor !== null && minor < 18) return false
  const name = normalizeName(adultForm.value.name)
  if (!name || normalizeName(c.fullName) !== name) return false
  const a = normalizePhone(adultForm.value.phone)
  const b = normalizePhone(c.phone)
  return !a || !b || a === b
}
const adultsAsChildren = computed(() => selectedChildren.value.filter(c => isTheAdult(c)))

// An adult may be an older sibling: warn, never forbid.
function ageOf(dob?: string | null): number | null {
  if (!dob) return null
  const d = new Date(dob)
  if (Number.isNaN(d.getTime())) return null
  const now = new Date()
  let years = now.getFullYear() - d.getFullYear()
  if (now.getMonth() < d.getMonth() || (now.getMonth() === d.getMonth() && now.getDate() < d.getDate())) years--
  return years
}
function adultAge(c: { dateOfBirth?: string | null }): number | null {
  const age = ageOf(c.dateOfBirth)
  return age !== null && age >= 18 ? age : null
}

const isStep1Valid = computed(() => {
  if (!applyGuardianOption.value && adultPatientId.value) return true
  return Boolean(adultForm.value.name.trim() && adultForm.value.phone.trim())
})

// Exact summary counts before saving
const newChildrenCount = computed(() =>
  selectedChildren.value.filter(c => c.isNew && !c.createdPatientId).length
)

const guardianApplyCount = computed(() => {
  if (!applyGuardianOption.value) return 0
  return selectedChildren.value.filter((c) => {
    const status = getChildGuardianStatus(c)
    return status === 'no_guardian' || status === 'new_child'
  }).length
})

const guardianSameCount = computed(() => {
  if (!applyGuardianOption.value) return 0
  return selectedChildren.value.filter(c => getChildGuardianStatus(c) === 'same_guardian').length
})

const guardianSkippedOtherCount = computed(() => {
  if (!applyGuardianOption.value) return 0
  return selectedChildren.value.filter(c => getChildGuardianStatus(c) === 'other_guardian').length
})

const siblingLinkCount = computed(() => {
  if (!canWriteRelationships.value || !linkSiblingsOption.value) return 0
  const eligible = selectedChildren.value.filter(c => !c.excludeFromSiblings).length
  return (eligible * (eligible - 1)) / 2
})

const parentLinkCount = computed(() => {
  if (!canWriteRelationships.value || !linkParentOption.value || !adultPatientId.value) return 0
  return selectedChildren.value.filter(c => (c.patientId || c.createdPatientId) !== adultPatientId.value).length
})

function resetState() {
  step.value = 1
  adultMode.value = 'search'
  adultPatientId.value = null
  adultLookupQuery.value = ''
  adultLookupResults.value = []
  adultLookupOpen.value = false
  adultLookupSearched.value = false
  childSearchQuery.value = ''
  childSearchResults.value = []
  showNewChildForm.value = false
  similarPatients.value = []
  similarChecked.value = false
  newChildError.value = null
  applyGuardianOption.value = true
  linkSiblingsOption.value = true
  linkParentOption.value = true
  isSaving.value = false
  saveErrorStep.value = null
  saveErrorMessage.value = null
  stepADone.value = false
  stepBDone.value = false
  guardianApplyResult.value = null
  relationshipsResult.value = null

  const g = props.originPatient.legal_guardian
  if (g) {
    adultForm.value = {
      name: g.name || '',
      relationship: g.relationship || 'parent',
      dni: g.dni || '',
      phone: g.phone || '',
      email: g.email || '',
      address: g.address || '',
      notes: g.notes || ''
    }
  } else {
    adultForm.value = {
      name: '',
      relationship: 'parent',
      dni: '',
      phone: '',
      email: '',
      address: '',
      notes: ''
    }
  }

  // Origin patient is always checked first; suggestions are NEVER auto-checked
  selectedChildren.value = [
    {
      key: `existing-${props.originPatient.id}`,
      patientId: props.originPatient.id,
      createdPatientId: null,
      isOrigin: true,
      isNew: false,
      firstName: props.originPatient.first_name,
      lastName: props.originPatient.last_name,
      fullName: `${props.originPatient.first_name} ${props.originPatient.last_name}`.trim(),
      dateOfBirth: props.originPatient.date_of_birth ?? null,
      phone: props.originPatient.phone ?? null,
      email: props.originPatient.email ?? null,
      address: null,
      existingGuardian: g
        ? { name: g.name, dni: g.dni ?? null, phone: g.phone }
        : null,
      alreadyLinkedSibling: false,
      excludeFromSiblings: false,
      note: ''
    }
  ]
  rawSuggestions.value = []
  existingSiblingIds.value = new Set()
}

async function initializeModal() {
  resetState()
  isLoadingInitial.value = true
  try {
    await ensureModulesLoaded()

    const [familyResp, relsResp] = await Promise.all([
      api.get<ApiResponse<PatientFamilyResponse>>(
        `/api/v1/patients_clinical/patients/${props.originPatient.id}/family`
      ).catch(() => ({ data: null })),
      canReadRelationships.value
        ? api.get<ApiResponse<Array<{ related_patient_id: string, relationship_type: string }>>>(
            `/api/v1/patient_relationships/patients/${props.originPatient.id}/relationships`
          ).catch(() => ({ data: [] }))
        : Promise.resolve({ data: [] })
    ])

    const siblingSet = new Set<string>()
    for (const rel of relsResp.data || []) {
      if (rel.relationship_type === 'sibling') {
        siblingSet.add(rel.related_patient_id)
      }
    }
    existingSiblingIds.value = siblingSet

    const family = familyResp.data
    if (family) {
      if (family.current_guardian) {
        if (!adultForm.value.name) {
          adultForm.value = {
            name: family.current_guardian.name,
            relationship: family.current_guardian.relationship || 'parent',
            dni: props.originPatient.legal_guardian?.dni || '',
            phone: family.current_guardian.phone,
            email: family.current_guardian.email || '',
            address: family.current_guardian.address || '',
            notes: props.originPatient.legal_guardian?.notes || ''
          }
        }
        if (family.current_guardian.matched_patient_id) {
          adultPatientId.value = family.current_guardian.matched_patient_id
        }
      }

      const combined: SuggestionEntry[] = []
      for (const ds of family.derived_siblings || []) {
        combined.push({
          patientId: ds.patient_id,
          firstName: ds.first_name,
          lastName: ds.last_name,
          fullName: ds.full_name,
          dateOfBirth: ds.date_of_birth ?? null,
          phone: ds.phone ?? null,
          guardianName: ds.guardian_name ?? null,
          guardianDniMasked: ds.guardian_dni_masked ?? null,
          guardianPhone: null,
          reasons: ['same_guardian_dni'],
          alreadyLinkedSibling: siblingSet.has(ds.patient_id)
        })
      }
      for (const s of family.suggestions || []) {
        combined.push({
          patientId: s.patient_id,
          firstName: s.first_name,
          lastName: s.last_name,
          fullName: s.full_name,
          dateOfBirth: s.date_of_birth ?? null,
          phone: s.phone ?? null,
          guardianName: s.guardian_name ?? null,
          guardianDniMasked: s.guardian_dni_masked ?? null,
          guardianPhone: s.guardian_phone ?? null,
          reasons: s.match_reasons,
          alreadyLinkedSibling: siblingSet.has(s.patient_id)
        })
      }
      rawSuggestions.value = combined
    }
  } finally {
    isLoadingInitial.value = false
  }
}

watch(
  () => props.open,
  (val) => {
    if (val) void initializeModal()
  },
  { immediate: true }
)

onBeforeUnmount(() => {
  if (adultLookupTimer) clearTimeout(adultLookupTimer)
  if (childSearchTimer) clearTimeout(childSearchTimer)
})

// Adult lookup (FC)
watch(adultLookupQuery, (raw) => {
  if (adultLookupTimer) clearTimeout(adultLookupTimer)
  const q = raw.trim()
  if (q.length < 2) {
    adultLookupGen++
    adultLookupResults.value = []
    adultLookupOpen.value = false
    adultLookupSearched.value = false
    adultLookupLoading.value = false
    return
  }
  adultLookupLoading.value = true
  adultLookupOpen.value = true
  adultLookupTimer = setTimeout(() => {
    void runAdultLookup(q)
  }, 250)
})

async function runAdultLookup(q: string) {
  const current = ++adultLookupGen
  try {
    const resp = await api.get<ApiResponse<GuardianCandidateSummary[]>>(
      '/api/v1/patients_clinical/legal-guardian-candidates',
      { query: { q, exclude_patient_id: props.originPatient.id } }
    )
    if (current !== adultLookupGen) return
    adultLookupResults.value = resp.data ?? []
    adultLookupSearched.value = true
    adultLookupOpen.value = true
  } catch {
    if (current !== adultLookupGen) return
    adultLookupResults.value = []
    adultLookupSearched.value = true
  } finally {
    if (current === adultLookupGen) adultLookupLoading.value = false
  }
}

async function selectAdultCandidate(candidate: GuardianCandidateSummary) {
  adultLookupOpen.value = false
  adultLookupLoading.value = true
  try {
    const resp = await api.get<ApiResponse<GuardianCandidateDetail>>(
      `/api/v1/patients_clinical/legal-guardian-candidates/${candidate.source}/${candidate.source_id}`
    )
    const detail = resp.data
    if (!detail) return
    adultForm.value = {
      ...adultForm.value,
      name: detail.name,
      dni: detail.dni ?? '',
      phone: detail.phone ?? '',
      email: detail.email ?? '',
      address: detail.address ?? ''
    }
    adultPatientId.value = detail.source === 'patient' ? detail.source_id : null
    adultLookupQuery.value = ''
    adultLookupResults.value = []
    adultLookupSearched.value = false
  } finally {
    adultLookupLoading.value = false
  }
}

function switchToNewAdult() {
  adultMode.value = 'new'
  adultPatientId.value = null
  adultForm.value = {
    name: '',
    relationship: adultForm.value.relationship || 'parent',
    dni: '',
    phone: '',
    email: '',
    address: '',
    notes: ''
  }
}

// Child patient search
watch(childSearchQuery, (raw) => {
  if (childSearchTimer) clearTimeout(childSearchTimer)
  const q = raw.trim()
  if (q.length < 2) {
    childSearchGen++
    childSearchResults.value = []
    childSearchLoading.value = false
    return
  }
  childSearchLoading.value = true
  childSearchTimer = setTimeout(() => {
    void runChildSearch(q)
  }, 250)
})

async function runChildSearch(q: string) {
  const current = ++childSearchGen
  try {
    const resp = await api.get<PaginatedResponse<Patient>>('/api/v1/patients', {
      query: { search: q, page: '1', page_size: '10' }
    })
    if (current !== childSearchGen) return
    const selectedIds = new Set(selectedChildren.value.map(c => c.patientId).filter(Boolean))
    childSearchResults.value = (resp.data || []).filter(
      p => !selectedIds.has(p.id) && p.id !== adultPatientId.value && !isTheAdult({ patientId: p.id, fullName: `${p.first_name} ${p.last_name}`.trim(), phone: p.phone, dateOfBirth: p.date_of_birth })
    )
  } catch {
    if (current !== childSearchGen) return
    childSearchResults.value = []
  } finally {
    if (current === childSearchGen) childSearchLoading.value = false
  }
}

async function addExistingChild(patient: Patient) {
  if (!canAddMoreChildren.value) return
  if (selectedChildren.value.some(c => c.patientId === patient.id)) return

  let guardian: LegalGuardian | null = null
  try {
    const gResp = await api.get<ApiResponse<LegalGuardian | null>>(
      `/api/v1/patients_clinical/patients/${patient.id}/legal-guardian`
    )
    guardian = gResp.data ?? null
  } catch {
    guardian = null
  }

  selectedChildren.value.push({
    key: `existing-${patient.id}`,
    patientId: patient.id,
    createdPatientId: null,
    isOrigin: false,
    isNew: false,
    firstName: patient.first_name,
    lastName: patient.last_name,
    fullName: `${patient.first_name} ${patient.last_name}`.trim(),
    dateOfBirth: patient.date_of_birth ?? null,
    phone: patient.phone ?? null,
    email: patient.email ?? null,
    address: null,
    existingGuardian: guardian
      ? { name: guardian.name, dni: guardian.dni ?? null, phone: guardian.phone }
      : null,
    alreadyLinkedSibling: existingSiblingIds.value.has(patient.id),
    excludeFromSiblings: false,
    note: ''
  })
  childSearchQuery.value = ''
  childSearchResults.value = []
}

function addSuggestionChild(s: SuggestionEntry) {
  if (!canAddMoreChildren.value) return
  if (selectedChildren.value.some(c => c.patientId === s.patientId)) return

  selectedChildren.value.push({
    key: `existing-${s.patientId}`,
    patientId: s.patientId,
    createdPatientId: null,
    isOrigin: false,
    isNew: false,
    firstName: s.firstName,
    lastName: s.lastName,
    fullName: s.fullName,
    dateOfBirth: s.dateOfBirth,
    phone: s.phone,
    email: null,
    address: null,
    existingGuardian: s.guardianName
      ? {
          name: s.guardianName,
          dniMasked: s.guardianDniMasked,
          phone: s.guardianPhone
        }
      : null,
    alreadyLinkedSibling: s.alreadyLinkedSibling,
    excludeFromSiblings: false,
    note: ''
  })
}

function removeChild(key: string) {
  selectedChildren.value = selectedChildren.value.filter(c => c.key !== key || c.isOrigin)
}

// New child inline form
function openNewChildForm() {
  if (!canCreatePatient.value || !canAddMoreChildren.value) return
  const addr = props.originPatient.address
  newChildDraft.value = {
    firstName: '',
    lastName: props.originPatient.last_name || '',
    dateOfBirth: '',
    phone: props.originPatient.phone || '',
    email: props.originPatient.email || '',
    street: addr?.street || '',
    postalCode: addr?.postal_code || '',
    city: addr?.city || ''
  }
  similarPatients.value = []
  similarChecked.value = false
  newChildError.value = null
  showNewChildForm.value = true
}

function cancelNewChildForm() {
  showNewChildForm.value = false
  similarPatients.value = []
  similarChecked.value = false
  newChildError.value = null
}

async function checkSimilarAndAddNewChild(forceCreate = false) {
  newChildError.value = null
  const first = newChildDraft.value.firstName.trim()
  const last = newChildDraft.value.lastName.trim()
  if (!first || !last) {
    newChildError.value = t('patients.family.newChild.nameRequired')
    return
  }

  if (!forceCreate && !similarChecked.value) {
    checkingSimilar.value = true
    try {
      const searchStr = `${first} ${last}`.trim()
      const resp = await api.get<PaginatedResponse<Patient>>('/api/v1/patients', {
        query: { search: searchStr, page: '1', page_size: '10' }
      })
      const normFirst = normalizeName(first)
      const normLast = normalizeName(last)
      const normPhone = normalizePhone(newChildDraft.value.phone)
      const dob = newChildDraft.value.dateOfBirth.trim()

      const matches = (resp.data || []).filter((p) => {
        const sameName = normalizeName(p.first_name) === normFirst && normalizeName(p.last_name) === normLast
        const sameDobAndPhone = Boolean(
          dob
          && normPhone
          && p.date_of_birth === dob
          && normalizePhone(p.phone) === normPhone
        )
        return sameName || sameDobAndPhone
      })

      similarChecked.value = true
      if (matches.length > 0) {
        similarPatients.value = matches
        return
      }
    } catch {
      similarChecked.value = true
    } finally {
      checkingSimilar.value = false
    }
  }

  const hasAddress = Boolean(
    newChildDraft.value.street.trim()
    || newChildDraft.value.postalCode.trim()
    || newChildDraft.value.city.trim()
  )
  newChildCounter++
  selectedChildren.value.push({
    key: `new-${newChildCounter}`,
    patientId: null,
    createdPatientId: null,
    isOrigin: false,
    isNew: true,
    firstName: first,
    lastName: last,
    fullName: `${first} ${last}`,
    dateOfBirth: newChildDraft.value.dateOfBirth.trim() || null,
    phone: newChildDraft.value.phone.trim() || null,
    email: newChildDraft.value.email.trim() || null,
    address: hasAddress
      ? {
          street: newChildDraft.value.street.trim(),
          postal_code: newChildDraft.value.postalCode.trim(),
          city: newChildDraft.value.city.trim(),
          country: props.originPatient.address?.country || 'ES'
        }
      : null,
    existingGuardian: null,
    alreadyLinkedSibling: false,
    excludeFromSiblings: false,
    note: ''
  })
  showNewChildForm.value = false
  similarPatients.value = []
  similarChecked.value = false
}

async function useSimilarPatient(patient: Patient) {
  await addExistingChild(patient)
  cancelNewChildForm()
}

// Wizard navigation
function nextStep() {
  if (step.value < 4) {
    step.value = (step.value + 1) as 1 | 2 | 3 | 4
  }
}

function prevStep() {
  if (step.value > 1 && step.value <= 4) {
    step.value = (step.value - 1) as 1 | 2 | 3 | 4
  }
}

function cancelModal() {
  isOpen.value = false
}

// Nothing about the family is saved yet when a child or the guardian is
// rejected: go back to fix the data (children already created are kept).
function backToFix() {
  step.value = saveErrorStep.value === 'guardian' ? 1 : 2
  saveErrorStep.value = null
  saveErrorMessage.value = null
}

// Save execution (step 0: create pending new children -> step A -> step B)
async function executeSave() {
  isSaving.value = true
  saveErrorStep.value = null
  saveErrorMessage.value = null

  // Step 0: Create any new children that do not yet have a createdPatientId
  try {
    for (const child of selectedChildren.value) {
      if (child.isNew && !child.createdPatientId) {
        const createBody: Record<string, unknown> = {
          first_name: child.firstName,
          last_name: child.lastName
        }
        if (child.dateOfBirth) createBody.date_of_birth = child.dateOfBirth
        if (child.phone) createBody.phone = child.phone
        if (child.email) createBody.email = child.email
        const created = await api.post<ApiResponse<Patient>>('/api/v1/patients', createBody, {
          errorToast: false
        })
        child.createdPatientId = created.data.id
        if (child.address) {
          await api.put(
            `/api/v1/patients/${created.data.id}/extended`,
            { address: child.address }
          ).catch(() => {})
        }
      }
    }
  } catch (err: unknown) {
    saveErrorStep.value = 'children'
    saveErrorMessage.value = errorMessage(err, t('patients.family.errors.createChild'))
    isSaving.value = false
    step.value = 5
    return
  }

  const allChildIds = selectedChildren.value
    .map(c => c.patientId || c.createdPatientId)
    .filter((id): id is string => Boolean(id))

  // Step A: Apply legal guardian in patients_clinical (idempotent)
  if (applyGuardianOption.value && !stepADone.value) {
    try {
      const resp = await api.post<ApiResponse<GuardianBulkApplyResponse>>(
        '/api/v1/patients_clinical/legal-guardians/apply',
        {
          name: adultForm.value.name.trim(),
          relationship: adultForm.value.relationship,
          dni: adultForm.value.dni.trim() || null,
          phone: adultForm.value.phone.trim(),
          email: adultForm.value.email.trim() || null,
          address: adultForm.value.address.trim() || null,
          notes: adultForm.value.notes.trim() || null,
          patient_ids: allChildIds
        },
        { errorToast: false }
      )
      guardianApplyResult.value = resp.data
      stepADone.value = true
    } catch (err: unknown) {
      saveErrorStep.value = 'guardian'
      saveErrorMessage.value = errorMessage(err, t('patients.family.errors.applyGuardian'))
      isSaving.value = false
      step.value = 5
      return
    }
  }

  // Step B: Create family relationships in patient_relationships (idempotent)
  const shouldCallB = canWriteRelationships.value
    && (linkSiblingsOption.value || (linkParentOption.value && Boolean(adultPatientId.value)))

  if (shouldCallB && !stepBDone.value) {
    try {
      const excludedIds = selectedChildren.value
        .filter(c => c.excludeFromSiblings)
        .map(c => c.patientId || c.createdPatientId)
        .filter((id): id is string => Boolean(id))
      const notesMap: Record<string, string> = {}
      for (const c of selectedChildren.value) {
        const cid = c.patientId || c.createdPatientId
        if (cid && c.note.trim()) {
          notesMap[cid] = c.note.trim()
        }
      }
      const resp = await api.post<ApiResponse<FamilyRelationshipResponse>>(
        '/api/v1/patient_relationships/relationships/family',
        {
          child_ids: allChildIds,
          parent_patient_id: linkParentOption.value ? adultPatientId.value : null,
          link_siblings: linkSiblingsOption.value,
          excluded_sibling_ids: excludedIds,
          notes: notesMap
        },
        { errorToast: false }
      )
      relationshipsResult.value = resp.data
      stepBDone.value = true
      dataBus.publish('patient_relationships')
    } catch (err: unknown) {
      saveErrorStep.value = 'relationships'
      saveErrorMessage.value = errorMessage(err, t('patients.family.errors.linkRelationships'))
      isSaving.value = false
      step.value = 5
      return
    }
  }

  isSaving.value = false
  step.value = 5
}

function getChildResultStatus(child: ChildEntry): GuardianApplyItemResult | undefined {
  const cid = child.patientId || child.createdPatientId
  if (!cid || !guardianApplyResult.value) return undefined
  return guardianApplyResult.value.results.find(r => r.patient_id === cid)
}
</script>

<template>
  <UModal
    v-model:open="isOpen"
    :title="t('patients.family.title')"
    :description="t('patients.family.subtitle')"
    :ui="{ content: 'sm:max-w-2xl' }"
  >
    <template #body>
      <div
        v-if="isLoadingInitial"
        class="space-y-3 py-4"
      >
        <USkeleton class="h-8 w-full" />
        <USkeleton class="h-24 w-full" />
      </div>

      <div
        v-else
        class="space-y-4"
      >
        <!-- Step indicator (steps 1-4) -->
        <nav
          v-if="step <= 4"
          class="flex items-center gap-2 text-xs text-muted border-b border-default pb-3 overflow-x-auto"
          aria-label="Steps"
        >
          <span
            v-for="n in [1, 2, 3, 4]"
            :key="n"
            class="inline-flex items-center gap-1.5 px-2 py-1 rounded-md whitespace-nowrap"
            :class="step === n ? 'bg-primary/10 text-primary font-semibold' : 'text-muted'"
          >
            <span>{{ n }}.</span>
            <span>{{ t(`patients.family.steps.step${n}`) }}</span>
          </span>
        </nav>

        <!-- STEP 1: Adult (Legal guardian) -->
        <section
          v-if="step === 1"
          data-test="family-step-1"
          class="space-y-4"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h3 class="text-sm font-semibold text-default">
              {{ t('patients.family.adult.heading') }}
            </h3>
            <div class="flex gap-2">
              <UButton
                size="xs"
                :variant="adultMode === 'search' ? 'soft' : 'ghost'"
                color="primary"
                @click="adultMode = 'search'"
              >
                {{ t('patients.family.adult.searchTab') }}
              </UButton>
              <UButton
                size="xs"
                :variant="adultMode === 'new' ? 'soft' : 'ghost'"
                color="neutral"
                data-test="family-adult-new-btn"
                @click="switchToNewAdult"
              >
                {{ t('patients.family.adult.newTab') }}
              </UButton>
            </div>
          </div>

          <!-- Lookup search (FC) -->
          <div
            v-if="adultMode === 'search'"
            class="space-y-2"
          >
            <UFormField :label="t('patients.legalGuardian.lookup.label')">
              <UInput
                v-model="adultLookupQuery"
                data-test="family-adult-lookup-input"
                icon="i-lucide-search"
                :placeholder="t('patients.legalGuardian.lookup.placeholder')"
                autocomplete="off"
                class="w-full"
              />
              <div
                v-if="adultLookupOpen"
                role="listbox"
                class="mt-1 w-full rounded-md border border-default bg-default shadow-sm max-h-52 overflow-y-auto"
              >
                <p
                  v-if="adultLookupLoading"
                  class="px-3 py-2 text-sm text-muted"
                >
                  {{ t('patients.legalGuardian.lookup.searching') }}
                </p>
                <p
                  v-else-if="adultLookupSearched && adultLookupResults.length === 0"
                  class="px-3 py-2 text-sm text-muted"
                >
                  {{ t('patients.legalGuardian.lookup.noResults', { query: adultLookupQuery.trim() }) }}
                </p>
                <button
                  v-for="item in adultLookupResults"
                  v-else
                  :key="`${item.source}-${item.source_id}`"
                  type="button"
                  role="option"
                  class="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-sm hover:bg-elevated"
                  @click="selectAdultCandidate(item)"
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
            </UFormField>
          </div>

          <!-- Adult fields -->
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <UFormField
              :label="t('patients.legalGuardian.name')"
              required
            >
              <UInput
                v-model="adultForm.name"
                data-test="family-adult-name"
                :placeholder="t('patients.legalGuardian.namePlaceholder')"
                class="w-full"
                @update:model-value="adultPatientId = null"
              />
            </UFormField>
            <UFormField
              :label="t('patients.legalGuardian.phone')"
              required
            >
              <UInput
                v-model="adultForm.phone"
                data-test="family-adult-phone"
                type="tel"
                :placeholder="t('patients.legalGuardian.phonePlaceholder')"
                class="w-full"
              />
            </UFormField>
            <UFormField :label="t('patients.legalGuardian.dni')">
              <UInput
                v-model="adultForm.dni"
                :placeholder="t('patients.legalGuardian.dniPlaceholder')"
                class="w-full"
              />
            </UFormField>
            <UFormField :label="t('patients.legalGuardian.email')">
              <UInput
                v-model="adultForm.email"
                type="email"
                :placeholder="t('patients.legalGuardian.emailPlaceholder')"
                class="w-full"
              />
            </UFormField>
            <UFormField
              :label="t('patients.legalGuardian.address')"
              class="sm:col-span-2"
            >
              <UInput
                v-model="adultForm.address"
                :placeholder="t('patients.legalGuardian.addressPlaceholder')"
                class="w-full"
              />
            </UFormField>
          </div>

          <p
            v-if="adultPatientId"
            class="text-xs text-primary flex items-center gap-1.5"
          >
            <UIcon
              name="i-lucide-user-check"
              class="w-4 h-4 shrink-0"
            />
            <span>{{ t('patients.family.adult.isPatientHint') }}</span>
          </p>
          <p
            v-else
            data-test="family-adult-non-patient-note"
            class="text-xs text-muted flex items-center gap-1.5"
          >
            <UIcon
              name="i-lucide-info"
              class="w-4 h-4 shrink-0"
            />
            <span>{{ t('patients.family.adult.notPatientHint') }}</span>
          </p>
        </section>

        <!-- STEP 2: Children + Suggestions + New child -->
        <section
          v-else-if="step === 2"
          data-test="family-step-2"
          class="space-y-4"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h3 class="text-sm font-semibold text-default">
              {{ t('patients.family.children.heading', { count: selectedChildren.length, max: MAX_CHILDREN }) }}
            </h3>
            <UButton
              v-if="canCreatePatient"
              size="xs"
              variant="soft"
              color="primary"
              icon="i-lucide-user-plus"
              data-test="family-new-child-toggle"
              :disabled="!canAddMoreChildren"
              @click="openNewChildForm"
            >
              {{ t('patients.family.newChild.button') }}
            </UButton>
          </div>

          <UAlert
            v-if="adultsAsChildren.length"
            color="error"
            variant="subtle"
            icon="i-lucide-triangle-alert"
            data-test="family-adult-as-child"
            :description="t('patients.family.children.adultIsChild', { name: adultsAsChildren.map(c => c.fullName).join(', ') })"
          />

          <!-- Selected children list -->
          <ul class="space-y-2">
            <li
              v-for="child in selectedChildren"
              :key="child.key"
              data-test="family-selected-child"
              class="rounded-md border border-default p-3 flex flex-wrap items-center justify-between gap-2"
            >
              <div class="min-w-0 flex-1 space-y-1">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="font-medium text-sm text-default">{{ child.fullName }}</span>
                  <UBadge
                    v-if="child.isOrigin"
                    size="xs"
                    color="primary"
                    variant="subtle"
                  >
                    {{ t('patients.family.children.originBadge') }}
                  </UBadge>
                  <UBadge
                    v-if="child.isNew"
                    size="xs"
                    color="info"
                    variant="subtle"
                  >
                    {{ t('patients.family.children.newBadge') }}
                  </UBadge>
                  <UBadge
                    v-if="child.alreadyLinkedSibling"
                    size="xs"
                    color="success"
                    variant="subtle"
                  >
                    {{ t('patients.family.children.alreadySibling') }}
                  </UBadge>
                </div>

                <p
                  v-if="adultAge(child) !== null && !isTheAdult(child)"
                  class="text-xs text-warning"
                  data-test="family-adult-age-warning"
                >
                  {{ t('patients.family.children.adultAgeWarning', { age: adultAge(child) }) }}
                </p>

                <!-- Guardian status badge -->
                <div class="text-xs flex flex-wrap items-center gap-2">
                  <span
                    v-if="getChildGuardianStatus(child) === 'no_guardian'"
                    class="text-muted"
                  >
                    {{ t('patients.family.children.statusNoGuardian') }}
                  </span>
                  <span
                    v-else-if="getChildGuardianStatus(child) === 'same_guardian'"
                    class="text-success"
                  >
                    {{ t('patients.family.children.statusSameGuardian') }}
                  </span>
                  <span
                    v-else-if="getChildGuardianStatus(child) === 'other_guardian'"
                    data-test="family-child-other-guardian"
                    class="text-warning flex items-center gap-1.5"
                  >
                    <UIcon
                      name="i-lucide-lock"
                      class="w-3.5 h-3.5 shrink-0"
                    />
                    <span>{{ t('patients.family.children.statusOtherGuardian', { name: child.existingGuardian?.name || '' }) }}</span>
                    <NuxtLink
                      v-if="child.patientId"
                      :to="`/patients/${child.patientId}`"
                      target="_blank"
                      class="underline text-primary"
                    >
                      {{ t('patients.family.children.openRecord') }}
                    </NuxtLink>
                  </span>
                  <span
                    v-else-if="getChildGuardianStatus(child) === 'new_child'"
                    class="text-muted"
                  >
                    {{ t('patients.family.children.statusNewPending') }}
                  </span>
                </div>
              </div>

              <UButton
                v-if="!child.isOrigin"
                icon="i-lucide-x"
                size="xs"
                variant="ghost"
                color="neutral"
                :aria-label="t('common.remove')"
                @click="removeChild(child.key)"
              />
            </li>
          </ul>

          <!-- Inline + New child mini form -->
          <div
            v-if="showNewChildForm"
            data-test="family-new-child-form"
            class="rounded-md border border-primary/30 bg-elevated/40 p-3 space-y-3"
          >
            <div class="flex items-center justify-between">
              <p class="text-sm font-medium text-default">
                {{ t('patients.family.newChild.title') }}
              </p>
              <UButton
                size="xs"
                variant="ghost"
                color="neutral"
                icon="i-lucide-x"
                @click="cancelNewChildForm"
              />
            </div>

            <p class="text-xs text-muted">
              {{ t('patients.family.newChild.privacyHint') }}
            </p>

            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <UFormField
                :label="t('patients.firstName')"
                required
              >
                <UInput
                  v-model="newChildDraft.firstName"
                  data-test="new-child-first-name"
                  class="w-full"
                  @update:model-value="similarChecked = false"
                />
              </UFormField>
              <UFormField
                :label="t('patients.lastName')"
                required
              >
                <UInput
                  v-model="newChildDraft.lastName"
                  data-test="new-child-last-name"
                  class="w-full"
                  @update:model-value="similarChecked = false"
                />
              </UFormField>
              <UFormField :label="t('patients.dateOfBirth')">
                <UInput
                  v-model="newChildDraft.dateOfBirth"
                  data-test="new-child-dob"
                  type="date"
                  class="w-full"
                  @update:model-value="similarChecked = false"
                />
              </UFormField>
              <UFormField :label="t('patients.phone')">
                <UInput
                  v-model="newChildDraft.phone"
                  data-test="new-child-phone"
                  type="tel"
                  class="w-full"
                  @update:model-value="similarChecked = false"
                />
              </UFormField>
              <UFormField :label="t('patients.email')">
                <UInput
                  v-model="newChildDraft.email"
                  type="email"
                  class="w-full"
                />
              </UFormField>
              <UFormField :label="t('patients.legalGuardian.address')">
                <UInput
                  v-model="newChildDraft.street"
                  class="w-full"
                />
              </UFormField>
            </div>

            <p
              v-if="newChildError"
              class="text-xs text-error"
            >
              {{ newChildError }}
            </p>

            <!-- Similar existing patients warning -->
            <div
              v-if="similarPatients.length > 0"
              data-test="new-child-similar-warning"
              role="alert"
              class="rounded-md border border-warning/40 bg-warning/10 p-3 space-y-2"
            >
              <p class="text-sm font-medium text-default">
                {{ t('patients.family.newChild.similarTitle') }}
              </p>
              <ul class="space-y-1.5">
                <li
                  v-for="p in similarPatients"
                  :key="p.id"
                  class="flex items-center justify-between gap-2 text-sm"
                >
                  <span class="truncate">
                    {{ p.first_name }} {{ p.last_name }}
                    <span
                      v-if="p.date_of_birth"
                      class="text-xs text-muted"
                    >· {{ p.date_of_birth }}</span>
                  </span>
                  <UButton
                    size="xs"
                    variant="soft"
                    color="primary"
                    data-test="new-child-use-similar"
                    @click="useSimilarPatient(p)"
                  >
                    {{ t('patients.family.newChild.useExisting') }}
                  </UButton>
                </li>
              </ul>
              <div class="pt-1">
                <UButton
                  size="xs"
                  variant="outline"
                  color="warning"
                  data-test="new-child-force-create"
                  @click="checkSimilarAndAddNewChild(true)"
                >
                  {{ t('patients.family.newChild.createAnyway') }}
                </UButton>
              </div>
            </div>

            <div class="flex justify-end gap-2">
              <UButton
                size="xs"
                variant="ghost"
                color="neutral"
                @click="cancelNewChildForm"
              >
                {{ t('common.cancel') }}
              </UButton>
              <UButton
                size="xs"
                color="primary"
                :loading="checkingSimilar"
                data-test="new-child-confirm-add"
                @click="checkSimilarAndAddNewChild(false)"
              >
                {{ t('patients.family.newChild.addToFamily') }}
              </UButton>
            </div>
          </div>

          <!-- Search existing patients to add -->
          <UFormField :label="t('patients.family.children.searchLabel')">
            <UInput
              v-model="childSearchQuery"
              data-test="family-child-search-input"
              icon="i-lucide-search"
              :placeholder="t('patients.family.children.searchPlaceholder')"
              :disabled="!canAddMoreChildren"
              autocomplete="off"
              class="w-full"
            />
            <div
              v-if="childSearchResults.length > 0 || childSearchLoading"
              class="mt-1 rounded-md border border-default bg-default max-h-44 overflow-y-auto"
            >
              <p
                v-if="childSearchLoading"
                class="px-3 py-2 text-xs text-muted"
              >
                {{ t('patients.legalGuardian.lookup.searching') }}
              </p>
              <button
                v-for="p in childSearchResults"
                v-else
                :key="p.id"
                type="button"
                class="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-elevated"
                @click="addExistingChild(p)"
              >
                <span>{{ p.first_name }} {{ p.last_name }}</span>
                <span
                  v-if="p.phone"
                  class="text-xs text-muted"
                  dir="ltr"
                >{{ p.phone }}</span>
              </button>
            </div>
          </UFormField>

          <!-- Possible siblings (NEVER auto-checked) -->
          <div
            v-if="visibleSuggestions.length > 0"
            class="space-y-2 pt-2 border-t border-default"
          >
            <p class="text-xs font-semibold uppercase tracking-wide text-muted">
              {{ t('patients.family.suggestions.heading') }}
            </p>
            <p class="text-xs text-muted">
              {{ t('patients.family.suggestions.hint') }}
            </p>
            <ul class="space-y-2">
              <li
                v-for="s in visibleSuggestions"
                :key="s.patientId"
                data-test="family-suggestion-item"
                class="rounded-md border border-dashed border-default p-2.5 flex flex-wrap items-center justify-between gap-2"
              >
                <div class="min-w-0">
                  <p class="text-sm font-medium text-default">
                    {{ s.fullName }}
                  </p>
                  <div class="flex flex-wrap items-center gap-1.5 mt-0.5">
                    <UBadge
                      v-for="reason in s.reasons"
                      :key="reason"
                      size="xs"
                      color="neutral"
                      variant="subtle"
                    >
                      {{ t(`patients.family.suggestions.reasons.${reason}`) }}
                    </UBadge>
                    <UBadge
                      v-if="s.alreadyLinkedSibling"
                      size="xs"
                      color="success"
                      variant="subtle"
                    >
                      {{ t('patients.family.children.alreadySibling') }}
                    </UBadge>
                  </div>
                </div>
                <UButton
                  size="xs"
                  variant="soft"
                  color="primary"
                  icon="i-lucide-plus"
                  data-test="family-add-suggestion"
                  :disabled="!canAddMoreChildren"
                  @click="addSuggestionChild(s)"
                >
                  {{ t('common.add') }}
                </UButton>
              </li>
            </ul>
          </div>
        </section>

        <!-- STEP 3: Options -->
        <section
          v-else-if="step === 3"
          data-test="family-step-3"
          class="space-y-4"
        >
          <div class="space-y-3 rounded-md border border-default p-3">
            <UCheckbox
              v-model="applyGuardianOption"
              :label="t('patients.family.options.applyGuardian', { name: adultForm.name || t('patients.family.adult.unnamed') })"
            />
            <UFormField
              v-if="applyGuardianOption"
              :label="t('patients.legalGuardian.relationship')"
              class="ps-6"
            >
              <USelect
                v-model="adultForm.relationship"
                :items="relationshipOptions"
                value-key="value"
                label-key="label"
                class="w-full sm:w-64"
              />
            </UFormField>
          </div>

          <!-- Relationships module options (only if installed + permitted) -->
          <div
            v-if="canWriteRelationships"
            class="space-y-3 rounded-md border border-default p-3"
          >
            <UCheckbox
              v-model="linkSiblingsOption"
              data-test="family-option-siblings"
              :label="t('patients.family.options.linkSiblings')"
            />

            <UCheckbox
              v-if="adultPatientId"
              v-model="linkParentOption"
              data-test="family-option-parent"
              :label="t('patients.family.options.linkParent', { name: adultForm.name || t('patients.family.adult.unnamed') })"
            />
            <p
              v-else
              class="text-xs text-muted ps-6"
            >
              {{ t('patients.family.adult.notPatientHint') }}
            </p>

            <!-- Per-child exclusion + optional note -->
            <div class="pt-2 border-t border-default space-y-2">
              <p class="text-xs font-medium text-muted">
                {{ t('patients.family.options.perChildHeading') }}
              </p>
              <div
                v-for="child in selectedChildren"
                :key="child.key"
                class="grid grid-cols-1 sm:grid-cols-2 gap-2 items-center rounded border border-default/60 p-2"
              >
                <div class="space-y-1">
                  <p class="text-sm font-medium text-default">
                    {{ child.fullName }}
                  </p>
                  <UCheckbox
                    v-if="linkSiblingsOption"
                    v-model="child.excludeFromSiblings"
                    :label="t('patients.family.options.excludeFromSiblings')"
                  />
                </div>
                <UInput
                  v-model="child.note"
                  size="sm"
                  :placeholder="t('patients.family.options.childNotePlaceholder')"
                />
              </div>
            </div>
          </div>

          <p
            v-else-if="!hasRelationshipsModule"
            data-test="family-relationships-inactive"
            class="rounded-md border border-default bg-elevated/40 px-3 py-2 text-xs text-muted"
          >
            {{ t('patients.family.relationshipsModuleInactive') }}
          </p>
        </section>

        <!-- STEP 4: Summary before saving -->
        <section
          v-else-if="step === 4"
          data-test="family-summary"
          class="space-y-3"
        >
          <h3 class="text-sm font-semibold text-default">
            {{ t('patients.family.summary.heading') }}
          </h3>

          <ul class="space-y-2 text-sm">
            <li
              v-if="newChildrenCount > 0"
              class="flex items-center gap-2"
            >
              <UIcon
                name="i-lucide-user-plus"
                class="w-4 h-4 text-primary shrink-0"
              />
              <span>{{ t('patients.family.summary.newChildren', { count: newChildrenCount }) }}</span>
            </li>
            <li
              v-if="applyGuardianOption"
              class="flex items-center gap-2"
            >
              <UIcon
                name="i-lucide-shield-check"
                class="w-4 h-4 text-primary shrink-0"
              />
              <span>{{ t('patients.family.summary.guardianApply', { count: guardianApplyCount }) }}</span>
            </li>
            <li
              v-if="guardianSameCount > 0"
              class="flex items-center gap-2 text-muted"
            >
              <UIcon
                name="i-lucide-check"
                class="w-4 h-4 shrink-0"
              />
              <span>{{ t('patients.family.summary.guardianSame', { count: guardianSameCount }) }}</span>
            </li>
            <li
              v-if="guardianSkippedOtherCount > 0"
              class="flex items-center gap-2 text-warning"
            >
              <UIcon
                name="i-lucide-lock"
                class="w-4 h-4 shrink-0"
              />
              <span>{{ t('patients.family.summary.guardianSkipped', { count: guardianSkippedOtherCount }) }}</span>
            </li>
            <li
              v-if="canWriteRelationships && linkSiblingsOption"
              class="flex items-center gap-2"
            >
              <UIcon
                name="i-lucide-users"
                class="w-4 h-4 text-primary shrink-0"
              />
              <span>{{ t('patients.family.summary.siblingLinks', { count: siblingLinkCount }) }}</span>
            </li>
            <li
              v-if="canWriteRelationships && linkParentOption && adultPatientId"
              class="flex items-center gap-2"
            >
              <UIcon
                name="i-lucide-git-branch"
                class="w-4 h-4 text-primary shrink-0"
              />
              <span>{{ t('patients.family.summary.parentLinks', { count: parentLinkCount }) }}</span>
            </li>
          </ul>
        </section>

        <!-- STEP 5: Result & partial retry -->
        <section
          v-else-if="step === 5"
          data-test="family-result"
          class="space-y-4"
        >
          <div
            v-if="saveErrorStep"
            role="alert"
            class="rounded-md border border-error/40 bg-error/10 p-3 space-y-2"
          >
            <p class="text-sm font-medium text-error">
              {{ saveErrorMessage }}
            </p>
            <div class="flex gap-2">
              <UButton
                size="xs"
                color="error"
                :loading="isSaving"
                :data-test="saveErrorStep === 'relationships' ? 'family-retry-relationships' : 'family-retry-save'"
                @click="executeSave"
              >
                {{ saveErrorStep === 'relationships' ? t('patients.family.retryRelationships') : t('patients.family.retry') }}
              </UButton>
            </div>
          </div>

          <div
            v-else
            class="rounded-md border border-success/40 bg-success/10 p-3 text-sm text-default"
          >
            {{ t('patients.family.result.success') }}
          </div>

          <!-- Per-child result list -->
          <ul class="space-y-2">
            <li
              v-for="child in selectedChildren"
              :key="child.key"
              class="rounded-md border border-default p-2.5 flex flex-wrap items-center justify-between gap-2 text-sm"
            >
              <div>
                <span class="font-medium text-default">{{ child.fullName }}</span>
                <UBadge
                  v-if="child.isNew && child.createdPatientId"
                  size="xs"
                  color="info"
                  variant="subtle"
                  class="ms-2"
                >
                  {{ t('patients.family.result.createdNew') }}
                </UBadge>
              </div>
              <div
                v-if="getChildResultStatus(child)"
                class="text-xs"
              >
                <span
                  v-if="getChildResultStatus(child)?.status === 'applied'"
                  class="text-success"
                >
                  {{ t('patients.family.result.statusApplied') }}
                </span>
                <span
                  v-else-if="getChildResultStatus(child)?.status === 'same'"
                  class="text-muted"
                >
                  {{ t('patients.family.result.statusSame') }}
                </span>
                <span
                  v-else-if="getChildResultStatus(child)?.status === 'has_other'"
                  class="text-warning"
                >
                  {{ t('patients.family.result.statusHasOther', { name: getChildResultStatus(child)?.existing_guardian_name || '' }) }}
                </span>
                <span
                  v-else
                  class="text-error"
                >
                  {{ t('patients.family.result.statusNotFound') }}
                </span>
              </div>
            </li>
          </ul>

          <div
            v-if="relationshipsResult"
            class="text-xs text-muted border-t border-default pt-2"
          >
            {{
              t('patients.family.result.relationshipsSummary', {
                created: relationshipsResult.created_count,
                existing: relationshipsResult.existing_count,
                rejected: relationshipsResult.rejected_count
              })
            }}
          </div>
        </section>
      </div>
    </template>

    <template #footer>
      <div class="flex w-full items-center justify-between gap-2">
        <UButton
          v-if="step <= 4"
          variant="ghost"
          color="neutral"
          data-test="family-cancel"
          @click="cancelModal"
        >
          {{ t('common.cancel') }}
        </UButton>
        <span v-else />

        <div class="flex items-center gap-2">
          <UButton
            v-if="step > 1 && step <= 4"
            variant="outline"
            color="neutral"
            data-test="family-step-prev"
            @click="prevStep"
          >
            {{ t('common.back') }}
          </UButton>

          <UButton
            v-if="step === 5 && (saveErrorStep === 'children' || saveErrorStep === 'guardian')"
            variant="outline"
            color="neutral"
            :disabled="isSaving"
            data-test="family-back-to-fix"
            @click="backToFix"
          >
            {{ t('common.back') }}
          </UButton>

          <UButton
            v-if="step < 4"
            color="primary"
            data-test="family-step-next"
            :disabled="(step === 1 && !isStep1Valid) || (step > 1 && adultsAsChildren.length > 0)"
            @click="nextStep"
          >
            {{ t('common.next') }}
          </UButton>

          <UButton
            v-else-if="step === 4"
            color="primary"
            :loading="isSaving"
            data-test="family-save"
            :disabled="adultsAsChildren.length > 0"
            @click="executeSave"
          >
            {{ t('common.save') }}
          </UButton>

          <UButton
            v-else
            color="primary"
            data-test="family-close-result"
            @click="cancelModal"
          >
            {{ t('common.close') }}
          </UButton>
        </div>
      </div>
    </template>
  </UModal>
</template>
