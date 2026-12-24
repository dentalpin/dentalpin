<script setup lang="ts">
/**
 * Header entry to the global record search (#1875): a button plus a modal.
 * ``/`` opens it from any page (the keyboard shortcut #420 reserves for
 * searching); on the home page the inline box takes the focus instead.
 * ``Cmd/Ctrl+K`` is left alone: the copilot and the settings palette use it.
 */
const { t } = useI18n()
const route = useRoute()

const isOpen = ref(false)
const homeBoxId = 'global-search-home-input'

function openOrFocus() {
  if (route.path === '/') {
    const home = document.getElementById(homeBoxId)
    if (home) {
      home.focus()
      return
    }
  }
  isOpen.value = true
}

defineShortcuts({
  '/': {
    usingInput: false,
    handler: openOrFocus
  }
})

watch(() => route.fullPath, () => {
  isOpen.value = false
})
</script>

<template>
  <div>
    <UButton
      variant="ghost"
      color="neutral"
      size="sm"
      icon="i-lucide-search"
      :aria-label="t('search.open')"
      :title="t('search.open')"
      @click="isOpen = true"
    >
      <span class="hidden sm:inline">{{ t('search.button') }}</span>
      <kbd class="hidden md:inline-flex items-center px-1.5 py-0.5 rounded bg-(--color-surface-muted) text-[10px] text-subtle ring-1 ring-[var(--color-border-subtle)]">/</kbd>
    </UButton>

    <UModal v-model:open="isOpen">
      <template #content>
        <div class="bg-(--color-surface) rounded-[var(--radius-lg)] p-4">
          <GlobalSearchBox
            v-if="isOpen"
            autofocus
            input-id="global-search-modal-input"
            @navigate="isOpen = false"
          />
        </div>
      </template>
    </UModal>
  </div>
</template>
