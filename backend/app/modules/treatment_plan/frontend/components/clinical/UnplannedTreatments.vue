<script setup lang="ts">
import type { ApiResponse } from '~~/app/types'
import { alreadyPlannedIn } from '../../utils/addItemError'

interface UnplannedTreatment {
  id: string
  clinical_type: string
  catalog_names: Record<string, string> | null
  scope: 'tooth' | 'multi_tooth' | 'global_mouth' | 'global_arch'
  arch: 'upper' | 'lower' | null
  tooth_numbers: number[]
  price_snapshot: string | null
  recorded_at: string
}

const props = defineProps<{ planId: string, patientId: string }>()
const emit = defineEmits<{ updated: [] }>()
const api = useApi()
const toast = useToast()
const { t, locale } = useI18n()
const { format } = useCurrency()
const base = '/api/v1/treatment_plan/treatment-plans'
const treatments = ref<UnplannedTreatment[]>([])
const selected = ref<string[]>([])
const open = ref(false)
const saving = ref(false)

function locationLabel(row: UnplannedTreatment) {
  if (row.scope === 'global_mouth') return t('odontogram.globals.category')
  if (row.scope === 'global_arch') {
    return row.arch === 'upper' ? t('odontogram.globals.upperArch') : t('odontogram.globals.lowerArch')
  }
  return `${t('clinical.tooth')} ${row.tooth_numbers.join(', ')}`
}

const options = computed(() => treatments.value.map(row => ({
  value: row.id,
  label: row.catalog_names?.[locale.value] || row.catalog_names?.es || row.catalog_names?.en
    || t(`odontogram.treatments.types.${row.clinical_type}`, row.clinical_type),
  description: `${locationLabel(row)} · ${format(row.price_snapshot)}`
})))

async function load() {
  try {
    const response = await api.get<ApiResponse<UnplannedTreatment[]>>(
      `${base}/patient/${props.patientId}/unplanned-treatments`, { errorToast: false }
    )
    treatments.value = response.data
  } catch {
    treatments.value = []
    toast.add({ title: t('errors.loadFailed'), color: 'error' })
  }
}

onMounted(load)

function show() {
  selected.value = treatments.value.map(row => row.id)
  open.value = true
}

async function addSelected() {
  if (saving.value || !selected.value.length) return
  saving.value = true
  try {
    await api.post(`${base}/${props.planId}/items/bulk`, {
      treatment_ids: selected.value
    }, { errorToast: false })
    treatments.value = treatments.value.filter(row => !selected.value.includes(row.id))
    open.value = false
    emit('updated')
  } catch (error) {
    const holder = alreadyPlannedIn(error)
    toast.add({
      title: holder === null
        ? t('errors.createFailed')
        : t('treatmentPlans.errors.treatmentAlreadyPlanned', { plan: holder }),
      color: 'error'
    })
    // Another user may have linked a treatment or locked the plan.
    emit('updated')
    await load()
    selected.value = selected.value.filter(id => treatments.value.some(row => row.id === id))
    if (!treatments.value.length) open.value = false
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UButton
    v-if="treatments.length"
    icon="i-lucide-list-plus"
    variant="soft"
    class="mb-3 w-full whitespace-normal text-start"
    :disabled="saving"
    @click="show"
  >
    {{ t('treatmentPlans.items.addFromChart') }}
    <UBadge
      class="ms-auto"
      variant="subtle"
    >
      {{ treatments.length }}
    </UBadge>
  </UButton>
  <UModal
    v-model:open="open"
    :title="t('treatmentPlans.items.addFromChart')"
    :dismissible="!saving"
    :close="!saving"
  >
    <template #body>
      <UCheckboxGroup
        v-model="selected"
        :items="options"
        :disabled="saving"
        variant="list"
      />
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton
          color="neutral"
          variant="ghost"
          :disabled="saving"
          @click="open = false"
        >
          {{ t('common.cancel') }}
        </UButton>
        <UButton
          :loading="saving"
          :disabled="!selected.length"
          @click="addSelected"
        >
          {{ t('treatmentPlans.items.addSelected', { count: selected.length }, selected.length) }}
        </UButton>
      </div>
    </template>
  </UModal>
</template>
