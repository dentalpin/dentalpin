import type {
  AllergyEntry,
  ApiResponse,
  MedicationEntry,
  MedicalHistory,
  SurgicalHistoryEntry,
  SystemicDiseaseEntry
} from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'

// A new object on every call: shared arrays carried one patient's entries
// into the next patient's history (#1045).
const emptyMedicalHistory = (): MedicalHistory => ({
  allergies: [],
  medications: [],
  systemic_diseases: [],
  surgical_history: [],
  is_pregnant: false,
  pregnancy_week: undefined,
  is_lactating: false,
  is_on_anticoagulants: false,
  anticoagulant_medication: undefined,
  inr_value: undefined,
  last_inr_date: undefined,
  is_smoker: false,
  smoking_frequency: undefined,
  alcohol_consumption: undefined,
  bruxism: false,
  adverse_reactions_to_anesthesia: false,
  anesthesia_reaction_details: undefined,
  last_updated_at: undefined,
  last_updated_by: undefined
})

export function useMedicalHistory(patientId: Ref<string | undefined>) {
  const api = useApi()
  const { t } = useI18n()
  const toast = useToast()
  const { can } = usePermissions()

  const medicalHistory = ref<MedicalHistory>(emptyMedicalHistory())
  // The PUT replaces the whole history: saving is only safe on a loaded one.
  const isLoaded = ref(false)
  const isLoading = ref(false)
  const isSaving = ref(false)
  const error = ref<string | null>(null)

  async function fetchMedicalHistory() {
    // The endpoint needs medical.read; without it useApi would toast a
    // 403 on every patient open (#1268).
    if (!patientId.value || !can(PERMISSIONS.medicalHistory.read)) return

    isLoading.value = true
    error.value = null

    try {
      const response = await api.get<ApiResponse<MedicalHistory>>(
        `/api/v1/patients_clinical/patients/${patientId.value}/medical-history`
      )
      medicalHistory.value = response.data || emptyMedicalHistory()
      isLoaded.value = true
    } catch (e) {
      error.value = t('patients.medicalHistory.fetchError')
      console.error('Failed to fetch medical history:', e)
    } finally {
      isLoading.value = false
    }
  }

  /** Saves ``edited`` (the edit modal's copy), or the current history. */
  async function saveMedicalHistory(edited?: MedicalHistory): Promise<boolean> {
    if (!patientId.value || !isLoaded.value) return false

    isSaving.value = true
    error.value = null

    try {
      const response = await api.put<ApiResponse<MedicalHistory>>(
        `/api/v1/patients_clinical/patients/${patientId.value}/medical-history`,
        edited ?? medicalHistory.value,
        // The catch below toasts its own save-error message.
        { errorToast: false }
      )
      medicalHistory.value = response.data
      // Cross-module refresh signal (#274): announce on the host data bus
      // that this module's data changed, so anonymous subscribers (e.g.
      // medical_reference's patient warning chips) can refetch. No
      // payload, no consumer coupling — see ADR 0021.
      useDataBus().publish('patients_clinical')
      toast.add({
        title: t('common.success'),
        description: t('patients.medicalHistory.saveSuccess'),
        color: 'success'
      })
      return true
    } catch (e) {
      const isStale = (e as { statusCode?: number }).statusCode === 409
      error.value = t(isStale ? 'patients.medicalHistory.saveConflict' : 'patients.medicalHistory.saveError')
      // Someone else saved meanwhile: load their version so reopening the
      // editor starts from it (#1780).
      if (isStale) await fetchMedicalHistory()
      toast.add({
        title: t('common.error'),
        description: t(isStale ? 'patients.medicalHistory.saveConflict' : 'patients.medicalHistory.saveError'),
        color: 'error'
      })
      console.error('Failed to save medical history:', e)
      return false
    } finally {
      isSaving.value = false
    }
  }

  // Allergy helpers
  function addAllergy(allergy: AllergyEntry) {
    medicalHistory.value.allergies.push(allergy)
  }

  function removeAllergy(index: number) {
    medicalHistory.value.allergies.splice(index, 1)
  }

  function updateAllergy(index: number, allergy: AllergyEntry) {
    medicalHistory.value.allergies[index] = allergy
  }

  // Medication helpers
  function addMedication(medication: MedicationEntry) {
    medicalHistory.value.medications.push(medication)
  }

  function removeMedication(index: number) {
    medicalHistory.value.medications.splice(index, 1)
  }

  function updateMedication(index: number, medication: MedicationEntry) {
    medicalHistory.value.medications[index] = medication
  }

  // Systemic disease helpers
  function addSystemicDisease(disease: SystemicDiseaseEntry) {
    medicalHistory.value.systemic_diseases.push(disease)
  }

  function removeSystemicDisease(index: number) {
    medicalHistory.value.systemic_diseases.splice(index, 1)
  }

  function updateSystemicDisease(index: number, disease: SystemicDiseaseEntry) {
    medicalHistory.value.systemic_diseases[index] = disease
  }

  // Surgical history helpers
  function addSurgicalHistory(entry: SurgicalHistoryEntry) {
    medicalHistory.value.surgical_history.push(entry)
  }

  function removeSurgicalHistory(index: number) {
    medicalHistory.value.surgical_history.splice(index, 1)
  }

  function updateSurgicalHistory(index: number, entry: SurgicalHistoryEntry) {
    medicalHistory.value.surgical_history[index] = entry
  }

  // Watch patientId and fetch when it changes
  watch(patientId, (newId) => {
    medicalHistory.value = emptyMedicalHistory()
    isLoaded.value = false
    if (newId) fetchMedicalHistory()
  }, { immediate: true })

  return {
    medicalHistory,
    isLoaded,
    isLoading,
    isSaving,
    error,
    fetchMedicalHistory,
    saveMedicalHistory,
    // Allergy helpers
    addAllergy,
    removeAllergy,
    updateAllergy,
    // Medication helpers
    addMedication,
    removeMedication,
    updateMedication,
    // Systemic disease helpers
    addSystemicDisease,
    removeSystemicDisease,
    updateSystemicDisease,
    // Surgical history helpers
    addSurgicalHistory,
    removeSurgicalHistory,
    updateSurgicalHistory
  }
}
