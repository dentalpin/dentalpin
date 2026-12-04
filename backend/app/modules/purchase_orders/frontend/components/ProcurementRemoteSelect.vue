<script setup lang="ts">
import { errorMessage } from '~~/app/utils/error'

/**
 * Server-searched picker for the procurement forms (#1375).
 *
 * The forms used to fill a USelect from one request of 100 rows, so an
 * inventory item or supplier past the 100th (sorted by name) could not be
 * picked. This asks the API for the typed text instead (debounced) and
 * keeps the selected option in the list so its label stays visible when
 * the results no longer contain it. A value set before mount (a form
 * reopened after cancel) gets its label from `resolve`.
 */
export interface RemoteOption {
  label: string
  value: string
}

const props = defineProps<{
  modelValue: string
  search: (query: string) => Promise<RemoteOption[]>
  resolve?: (id: string) => Promise<RemoteOption | null>
  placeholder?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const { t } = useI18n()
const toast = useToast()
const searchTerm = ref('')
const results = ref<RemoteOption[]>([])
const selected = ref<RemoteOption | null>(null)
const loading = ref(false)
let timer: ReturnType<typeof setTimeout> | null = null
let requestSeq = 0

const items = computed(() => {
  const sel = selected.value
  if (sel && sel.value === props.modelValue && !results.value.some(o => o.value === sel.value)) {
    return [sel, ...results.value]
  }
  return results.value
})

async function runSearch(query: string) {
  const seq = ++requestSeq
  loading.value = true
  try {
    const found = await props.search(query)
    if (seq === requestSeq) results.value = found
  } catch (e) {
    if (seq === requestSeq) {
      results.value = []
      toast.add({ title: t('procurement.common.loadError'), description: errorMessage(e, ''), color: 'error' })
    }
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

watch(searchTerm, (query) => {
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => runSearch(query.trim()), 250)
})

function onOpen(open: boolean) {
  if (open && results.value.length === 0 && !loading.value) runSearch(searchTerm.value.trim())
}

function onSelect(value: string) {
  const option = items.value.find(o => o.value === value)
  if (option) selected.value = option
  emit('update:modelValue', value)
}

watch(
  () => props.modelValue,
  async (id) => {
    if (!id) {
      selected.value = null
      return
    }
    if (selected.value?.value === id) return
    const known = results.value.find(o => o.value === id)
    if (known) {
      selected.value = known
      return
    }
    if (!props.resolve) return
    try {
      const option = await props.resolve(id)
      if (option && props.modelValue === id) selected.value = option
    } catch {
      // The id is what gets saved; a missing label is cosmetic.
    }
  },
  { immediate: true }
)

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer)
})
</script>

<template>
  <USelectMenu
    v-model:search-term="searchTerm"
    :model-value="modelValue || undefined"
    :items="items"
    value-key="value"
    :loading="loading"
    :placeholder="placeholder"
    ignore-filter
    @update:model-value="onSelect"
    @update:open="onOpen"
  />
</template>
