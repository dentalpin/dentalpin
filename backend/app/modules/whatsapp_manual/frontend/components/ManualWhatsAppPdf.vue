<script setup lang="ts">
import { useDocumentPdf } from '~~/app/composables/useDocumentPdf'
import { useManualWhatsApp, type ManualWhatsAppDraft } from '../composables/useManualWhatsApp'

const props = defineProps<{ row: ManualWhatsAppDraft }>()
const emit = defineEmits<{ close: [] }>()
const { t } = useI18n()
const api = useManualWhatsApp()
const fetchPdf = useDocumentPdf()
const toast = useToast()
const file = shallowRef<File>()
const sharing = ref(false)
const nativeShare = ref(false)
const controller = new AbortController()

onUnmounted(() => controller.abort())
onMounted(async () => {
  // Prepare only the selected document, before the user's share gesture.
  const { budget_id: budgetId, invoice_id: invoiceId } = props.row
  const kind = budgetId ? 'budget' : 'invoice'
  const id = budgetId || invoiceId
  if (!id) return
  try {
    const blob = await fetchPdf(kind, id, false, controller.signal)
    if (controller.signal.aborted) return
    const pdf = new File([blob], `${kind}-${id}.pdf`, { type: 'application/pdf' })
    file.value = pdf
    nativeShare.value = typeof navigator.share === 'function' && !!navigator.canShare?.({ files: [pdf] })
  } catch {
    if (controller.signal.aborted) return
    toast.add({ title: t('common.pdfLoadError'), color: 'error' })
    emit('close')
  }
})

async function openPdf() {
  const pdf = file.value
  if (!pdf || sharing.value) return
  sharing.value = true
  const popup = nativeShare.value ? null : window.open('about:blank', '_blank')
  if (popup) popup.opener = null
  try {
    // Never cache permission with the file. Recheck even after a cancelled share.
    const { data: url } = await api.open(props.row.id)
    if (controller.signal.aborted) {
      popup?.close()
      return
    }
    if (nativeShare.value) {
      const text = new URL(url).searchParams.get('text') || ''
      await navigator.share({ files: [pdf], text })
    } else {
      const link = document.createElement('a')
      link.href = URL.createObjectURL(pdf)
      link.download = pdf.name
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 1000)
      toast.add({ title: t('whatsapp_manual.attachPdf'), color: 'info' })
      if (popup) popup.location.replace(url)
      else window.location.assign(url)
    }
    emit('close')
  } catch (error) {
    popup?.close()
    if (controller.signal.aborted || (error instanceof Error && error.name === 'AbortError')) return
    // A slow consent check may outlive transient browser activation.
    if (nativeShare.value && error instanceof Error && error.name === 'NotAllowedError') {
      nativeShare.value = false
      return
    }
    toast.add({ title: t('whatsapp_manual.openError'), color: 'error' })
    emit('close')
  } finally {
    sharing.value = false
  }
}
</script>

<template>
  <UModal
    :open="true"
    :title="t('whatsapp_manual.openPdf')"
    :description="row.phone"
    @update:open="value => { if (!value) emit('close') }"
  >
    <template #body>
      <p role="status">
        {{ !file ? t('common.loading') : nativeShare ? t('whatsapp_manual.chooseChat') : t('whatsapp_manual.attachPdf') }}
      </p>
    </template>
    <template #footer>
      <UButton
        color="neutral"
        variant="outline"
        :label="t('common.cancel')"
        @click="emit('close')"
      />
      <UButton
        :loading="!file || sharing"
        :label="nativeShare ? t('whatsapp_manual.sharePdf') : t('whatsapp_manual.downloadOpen')"
        @click="openPdf"
      />
    </template>
  </UModal>
</template>
