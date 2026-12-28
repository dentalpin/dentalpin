<script setup lang="ts">
import { computed, ref } from 'vue'
import { parseDateOnly } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'

interface Props {
  /** ISO date string anchored to day 1 of the target month (YYYY-MM-01). */
  modelValue: string
  clearable?: boolean
  disabled?: boolean
}

const props = defineProps<Props>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const { t, locale } = useI18n()

const open = ref(false)

const currentDate = computed(() => {
  const value = props.modelValue
  // Tolerate YYYY-MM input from upstream pickers.
  const iso = value.length === 7 ? `${value}-01` : value
  const d = parseDateOnly(iso)
  return isNaN(d.getTime()) ? new Date() : d
})

const viewYear = ref(currentDate.value.getFullYear())

const monthLabels = computed(() => {
  const fmt = new Intl.DateTimeFormat(intlLocale(locale.value), { month: 'short' })
  return Array.from({ length: 12 }, (_, i) => fmt.format(new Date(2000, i, 1)))
})

const triggerLabel = computed(() =>
  !props.modelValue
    ? t('recalls.filters.allMonths')
    : new Intl.DateTimeFormat(intlLocale(locale.value), {
        year: 'numeric',
        month: 'long'
      }).format(currentDate.value)
)

const selectedYear = computed(() => currentDate.value.getFullYear())
const selectedMonth = computed(() => currentDate.value.getMonth())

function pick(monthIdx: number) {
  const y = String(viewYear.value).padStart(4, '0')
  const m = String(monthIdx + 1).padStart(2, '0')
  emit('update:modelValue', `${y}-${m}-01`)
  open.value = false
}

function shiftYear(delta: number) {
  viewYear.value += delta
}

function goToday() {
  const today = new Date()
  viewYear.value = today.getFullYear()
  pick(today.getMonth())
}
</script>

<template>
  <UPopover
    v-model:open="open"
    :ui="{ content: 'w-64' }"
  >
    <UButton
      color="neutral"
      variant="outline"
      :label="triggerLabel"
      :disabled="disabled"
      icon="i-lucide-calendar"
      trailing-icon="i-lucide-chevron-down"
      class="w-full justify-between"
    />
    <template #content>
      <div class="p-3 space-y-3">
        <div class="flex items-center justify-between">
          <UButton
            icon="i-lucide-chevron-left"
            size="xs"
            variant="ghost"
            color="neutral"
            :aria-label="t('common.previousYear')"
            @click="shiftYear(-1)"
          />
          <span class="font-medium tnum">{{ viewYear }}</span>
          <UButton
            icon="i-lucide-chevron-right"
            size="xs"
            variant="ghost"
            color="neutral"
            :aria-label="t('common.nextYear')"
            @click="shiftYear(1)"
          />
        </div>
        <div class="grid grid-cols-3 gap-1">
          <UButton
            v-for="(label, i) in monthLabels"
            :key="i"
            :variant="
              modelValue && viewYear === selectedYear && i === selectedMonth ? 'solid' : 'soft'
            "
            :color="
              modelValue && viewYear === selectedYear && i === selectedMonth ? 'primary' : 'neutral'
            "
            size="sm"
            class="capitalize justify-center"
            :label="label"
            @click="pick(i)"
          />
        </div>
        <UButton
          v-if="clearable"
          variant="link"
          color="neutral"
          size="xs"
          class="w-full justify-center"
          @click="emit('update:modelValue', ''); open = false"
        >
          {{ t('recalls.filters.allMonths') }}
        </UButton>
        <UButton
          variant="link"
          color="primary"
          size="xs"
          class="w-full justify-center"
          @click="goToday"
        >
          {{ $t('recalls.filters.thisMonth') }}
        </UButton>
      </div>
    </template>
  </UPopover>
</template>
