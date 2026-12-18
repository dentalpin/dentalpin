<script setup lang="ts">
import { useDocumentPdf, type PdfDocument } from '~~/app/composables/useDocumentPdf'

const props = defineProps<{ kind: PdfDocument, id: string, draft: boolean }>()
const open = defineModel<boolean>('open', { required: true })
const { t, locale } = useI18n()
const toast = useToast()
const fetchPdf = useDocumentPdf()
const url = ref('')

watch([open, () => props.id, () => props.draft, locale], async ([visible], _, onCleanup) => {
  if (!visible) return
  const controller = new AbortController()
  onCleanup(() => {
    controller.abort()
    if (url.value) URL.revokeObjectURL(url.value)
    url.value = ''
  })
  try {
    const pdf = await fetchPdf(props.kind, props.id, props.draft, controller.signal)
    if (!controller.signal.aborted) url.value = URL.createObjectURL(pdf)
  } catch {
    if (controller.signal.aborted) return
    open.value = false
    toast.add({ title: t('common.pdfLoadError'), color: 'error' })
  }
}, { immediate: true })
</script>

<template>
  <UModal
    v-model:open="open"
    :title="t('common.viewPdf')"
    :ui="{ content: 'sm:max-w-5xl', body: 'p-0 sm:p-0' }"
  >
    <template #body>
      <iframe
        v-if="url"
        :src="url"
        :title="t('common.viewPdf')"
        class="h-[75dvh] w-full border-0"
      />
      <div
        v-else
        role="status"
        class="flex h-[75dvh] items-center justify-center gap-2 text-muted"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-5 animate-spin"
        />
        {{ t('common.loading') }}
      </div>
    </template>
  </UModal>
</template>
