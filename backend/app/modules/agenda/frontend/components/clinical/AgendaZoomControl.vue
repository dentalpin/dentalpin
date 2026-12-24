<script setup lang="ts">
import { useAgendaZoom } from '../../composables/useAgendaZoom'

const { t } = useI18n()
const { zoomPercent, canZoomIn, canZoomOut, zoomIn, zoomOut } = useAgendaZoom()
</script>

<template>
  <div
    class="inline-flex items-center gap-1 rounded-token-md border border-[var(--color-border)] bg-surface px-1 py-0.5"
    role="group"
    :aria-label="t('appointments.zoom.label')"
    :title="t('appointments.zoom.wheelHint')"
  >
    <UButton
      size="xs"
      variant="ghost"
      color="neutral"
      icon="i-lucide-minus"
      data-testid="agenda-zoom-out"
      :disabled="!canZoomOut"
      :aria-label="t('appointments.zoom.out')"
      @click="zoomOut"
    />
    <span
      class="min-w-[3rem] text-center text-caption text-muted tnum select-none"
      data-testid="agenda-zoom-value"
    >
      {{ zoomPercent }}%
    </span>
    <UButton
      size="xs"
      variant="ghost"
      color="neutral"
      icon="i-lucide-plus"
      data-testid="agenda-zoom-in"
      :disabled="!canZoomIn"
      :aria-label="t('appointments.zoom.in')"
      @click="zoomIn"
    />
  </div>
</template>
