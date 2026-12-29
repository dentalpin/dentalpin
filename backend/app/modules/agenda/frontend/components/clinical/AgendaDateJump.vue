<script setup lang="ts">
/**
 * The agenda's date label turned into a "go to a date" button. Desktop
 * opens a popover; mobile opens a bottom sheet (same pattern as the
 * mobile slot finder). Emits `jump` with the chosen day; each view then
 * decides how to show it (week, day, kanban, mobile day).
 */
import AgendaDateJumpPanel from './AgendaDateJumpPanel.vue'

defineProps<{
  label: string
  today: Date
  rangeStart: Date
  rangeEnd: Date
  professionalIds?: string[]
  mobile?: boolean
  labelClass?: string
  testId?: string
}>()

const emit = defineEmits<{ jump: [date: Date] }>()

const { t } = useI18n()
const open = ref(false)

function onSelect(date: Date) {
  open.value = false
  emit('jump', date)
}
</script>

<template>
  <USlideover
    v-if="mobile"
    v-model:open="open"
    side="bottom"
    :title="t('appointments.jump.title')"
    :ui="{ content: 'rounded-t-2xl max-h-[90dvh] bg-surface' }"
  >
    <button
      type="button"
      :data-testid="testId ?? 'date-jump-trigger'"
      :aria-label="`${label}. ${t('appointments.jump.open')}`"
      class="flex items-center justify-center gap-1.5 min-w-0 rounded-token-md px-2 min-h-11 hover:bg-surface-muted"
      :class="labelClass"
    >
      <span class="truncate">{{ label }}</span>
      <UIcon
        name="i-lucide-chevron-down"
        class="size-4 shrink-0 text-subtle"
      />
    </button>
    <template #body>
      <AgendaDateJumpPanel
        :today="today"
        :range-start="rangeStart"
        :range-end="rangeEnd"
        :professional-ids="professionalIds"
        @select="onSelect"
      />
    </template>
  </USlideover>

  <UPopover
    v-else
    v-model:open="open"
  >
    <button
      type="button"
      :data-testid="testId ?? 'date-jump-trigger'"
      :aria-label="`${label}. ${t('appointments.jump.open')}`"
      class="inline-flex items-center gap-2 min-w-0 rounded-token-md px-2 py-1 hover:bg-surface-muted cursor-pointer"
      :class="labelClass"
    >
      <span class="truncate">{{ label }}</span>
      <UIcon
        name="i-lucide-chevron-down"
        class="size-5 shrink-0 text-subtle"
      />
    </button>
    <template #content>
      <div class="w-80 p-3">
        <AgendaDateJumpPanel
          :today="today"
          :range-start="rangeStart"
          :range-end="rangeEnd"
          :professional-ids="professionalIds"
          @select="onSelect"
        />
      </div>
    </template>
  </UPopover>
</template>
