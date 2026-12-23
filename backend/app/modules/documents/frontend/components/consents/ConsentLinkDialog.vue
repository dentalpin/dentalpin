<script setup lang="ts">
// QR and copyable link of a signing link (30 minutes, single use).
defineProps<{ url: string, qr: string }>()
const open = defineModel<boolean>('open', { default: false })
const { t } = useI18n()
const toast = useToast()

async function copy(url: string) {
  await navigator.clipboard.writeText(url)
  toast.add({ title: t('common.copied'), color: 'success' })
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="t('documents.consent.qrTitle')"
  >
    <template #body>
      <div class="space-y-3 text-center">
        <img
          v-if="qr"
          :src="qr"
          :alt="t('documents.consent.qrTitle')"
          class="mx-auto h-56 w-56"
          data-testid="consent-link-qr"
        >
        <p class="break-all text-xs text-muted-foreground">
          {{ url }}
        </p>
        <p class="text-xs text-muted-foreground">
          {{ t('documents.consent.linkHelp') }}
        </p>
        <UButton
          icon="i-lucide-copy"
          variant="outline"
          @click="copy(url)"
        >
          {{ t('documents.consent.copy') }}
        </UButton>
      </div>
    </template>
  </UModal>
</template>
