<script setup lang="ts">
/**
 * "Performed by" picker for marking a treatment as performed (#1606).
 *
 * Lists the clinic's active professionals and pre-fills the current user when
 * they are one, so the common case needs no extra click. When the current user
 * is not a professional the value stays `null` and the server applies its
 * default (assigned professional, then the user). Pass `defaultId` to
 * pre-fill someone else (e.g. the appointment's professional).
 */
const model = defineModel<string | null>({ default: null })
const open = defineModel<boolean>('open', { default: false })
const props = withDefaults(defineProps<{
  defaultId?: string | null
  fallbackDefaultId?: string | null
  defaultToCurrent?: boolean
  placeholder?: string
}>(), {
  defaultToCurrent: true
})
const emit = defineEmits<{
  ready: []
}>()

const { user } = useAuth()
const { professionals, fetchProfessionals, getProfessionalFullName } = useProfessionals()

const items = computed(() =>
  professionals.value.map(p => ({ value: p.id, label: getProfessionalFullName(p) }))
)

onMounted(async () => {
  await fetchProfessionals()
  if (!model.value) {
    const candidates = props.defaultToCurrent
      ? [props.defaultId, props.fallbackDefaultId, user.value?.id]
      : [props.defaultId, props.fallbackDefaultId]
    const preferred = candidates.find(
      id => id && professionals.value.some(p => p.id === id)
    )
    if (preferred) model.value = preferred
  }
  await nextTick()
  emit('ready')
})
</script>

<template>
  <USelect
    v-model:open="open"
    :model-value="model ?? undefined"
    :items="items"
    value-key="value"
    label-key="label"
    icon="i-lucide-user"
    :placeholder="placeholder"
    class="w-full"
    @update:model-value="(v: string | undefined) => model = v ?? null"
  />
</template>
