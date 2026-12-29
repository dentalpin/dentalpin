<script setup lang="ts">
// Toolbar slot for the invoice list. Multi-select severity filter +
// one-click "Solo problemas" chip that preselects warning + error.
// Talks to billing via the generic onChange callback in ctx — billing
// stores the value and re-fetches.

interface FilterCtx {
  severity: string[]
  onChange: (next: string[]) => void
  clinic?: { country?: string | null } | null
}

const props = defineProps<{ ctx: FilterCtx }>()
const { t } = useI18n()

type Severity = 'ok' | 'warning' | 'pending' | 'error'

interface Option {
  value: Severity
  label: string
}

const options = computed<Option[]>(() => [
  { value: 'ok', label: t('verifactu.filter.options.ok') },
  { value: 'warning', label: t('verifactu.filter.options.warning') },
  { value: 'pending', label: t('verifactu.filter.options.pending') },
  { value: 'error', label: t('verifactu.filter.options.error') }
])

const selected = computed(() => props.ctx.severity ?? [])

const PROBLEM_SET: string[] = ['error', 'warning']
const onlyProblems = computed(() =>
  PROBLEM_SET.every(s => selected.value.includes(s))
  && selected.value.every(s => PROBLEM_SET.includes(s))
)

function toggleOnlyProblems() {
  if (onlyProblems.value) {
    props.ctx.onChange([])
  } else {
    props.ctx.onChange([...PROBLEM_SET])
  }
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-2">
    <FilterChipMulti
      :model-value="selected"
      :items="options"
      :label="t('verifactu.filter.label')"
      icon="i-lucide-shield-check"
      @update:model-value="ctx.onChange"
    />
    <UButton
      :variant="onlyProblems ? 'solid' : 'soft'"
      :color="onlyProblems ? 'error' : 'neutral'"
      size="sm"
      icon="i-lucide-alert-octagon"
      @click="toggleOnlyProblems"
    >
      {{ t('verifactu.filter.shortcut') }}
    </UButton>
  </div>
</template>
