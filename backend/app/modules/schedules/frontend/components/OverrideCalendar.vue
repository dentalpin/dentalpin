<script setup lang="ts" generic="T extends { id: string, start_date: string, end_date: string, kind: string, reason: string | null }">
import { toISODate } from '~~/app/utils/wallClock'

const props = defineProps<{
  overrides: T[]
  canWrite: boolean
  kindLabels: Record<string, string>
}>()

const emit = defineEmits<{
  add: []
  edit: [override: T]
  delete: [override: T]
}>()

const { t } = useI18n()

const showPast = ref(false)

const upcomingOverrides = computed(() => {
  const today = toISODate(new Date())
  return props.overrides
    .filter(o => o.end_date >= today)
    .sort((a, b) => a.start_date.localeCompare(b.start_date) || a.end_date.localeCompare(b.end_date))
})

const pastOverrides = computed(() => {
  const today = toISODate(new Date())
  return props.overrides
    .filter(o => o.end_date < today)
    .sort((a, b) => b.end_date.localeCompare(a.end_date) || b.start_date.localeCompare(a.start_date))
})

watch(() => pastOverrides.value.length, (len) => {
  if (len === 0) showPast.value = false
})
</script>

<template>
  <div>
    <div class="flex items-center justify-between mb-3">
      <h3 class="text-base font-semibold">
        {{ t('schedules.clinicHours.overrides') }}
      </h3>
      <UButton
        v-if="canWrite"
        size="sm"
        icon="i-lucide-plus"
        @click="emit('add')"
      >
        {{ t('schedules.overrides.add') }}
      </UButton>
    </div>

    <div
      v-if="overrides.length === 0"
      class="text-sm text-gray-400 italic text-center py-6 border border-dashed rounded-lg"
    >
      {{ t('schedules.overrides.noOverrides') }}
    </div>

    <div v-else>
      <div
        v-if="upcomingOverrides.length > 0"
        data-testid="upcoming-overrides"
        class="space-y-2"
      >
        <div
          v-for="o in upcomingOverrides"
          :key="o.id"
          data-testid="override-item"
          class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-800"
        >
          <UBadge
            :color="o.kind === 'closed' || o.kind === 'unavailable' ? 'error' : 'warning'"
            variant="subtle"
          >
            {{ kindLabels[o.kind] ?? o.kind }}
          </UBadge>
          <div class="flex-1 min-w-0">
            <div class="font-medium truncate">
              {{ o.reason || '—' }}
            </div>
            <div class="text-sm text-gray-500">
              {{ o.start_date }} → {{ o.end_date }}
            </div>
          </div>
          <UButton
            v-if="canWrite"
            size="xs"
            variant="ghost"
            icon="i-lucide-pencil"
            :aria-label="t('common.edit')"
            @click="emit('edit', o)"
          />
          <UButton
            v-if="canWrite"
            size="xs"
            variant="ghost"
            color="error"
            icon="i-lucide-trash-2"
            :aria-label="t('common.delete')"
            @click="emit('delete', o)"
          />
        </div>
      </div>

      <div
        v-else
        class="text-sm text-gray-400 italic text-center py-6 border border-dashed rounded-lg"
      >
        {{ t('schedules.overrides.noUpcoming') }}
      </div>

      <div
        v-if="pastOverrides.length > 0"
        class="mt-4 pt-3 border-t border-gray-200 dark:border-gray-800"
      >
        <UButton
          data-testid="toggle-past-overrides"
          size="xs"
          variant="ghost"
          color="neutral"
          :icon="showPast ? 'i-lucide-chevron-up' : 'i-lucide-chevron-down'"
          :aria-expanded="showPast"
          @click="showPast = !showPast"
        >
          {{ showPast ? t('schedules.overrides.hidePast') : t('schedules.overrides.showPast', { count: pastOverrides.length }) }}
        </UButton>

        <div
          v-if="showPast"
          data-testid="past-overrides"
          class="mt-3 space-y-2"
        >
          <h4 class="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-400">
            {{ t('schedules.overrides.pastHeading') }}
          </h4>
          <div
            v-for="o in pastOverrides"
            :key="o.id"
            data-testid="override-item"
            class="flex items-center gap-3 p-3 rounded-lg border border-gray-200 dark:border-gray-800 bg-gray-50/60 dark:bg-gray-900/40 opacity-65"
          >
            <UBadge
              :color="o.kind === 'closed' || o.kind === 'unavailable' ? 'error' : 'warning'"
              variant="subtle"
            >
              {{ kindLabels[o.kind] ?? o.kind }}
            </UBadge>
            <div class="flex-1 min-w-0">
              <div class="font-medium truncate">
                {{ o.reason || '—' }}
              </div>
              <div class="text-sm text-gray-500">
                {{ o.start_date }} → {{ o.end_date }}
              </div>
            </div>
            <UButton
              v-if="canWrite"
              size="xs"
              variant="ghost"
              icon="i-lucide-pencil"
              :aria-label="t('common.edit')"
              @click="emit('edit', o)"
            />
            <UButton
              v-if="canWrite"
              size="xs"
              variant="ghost"
              color="error"
              icon="i-lucide-trash-2"
              :aria-label="t('common.delete')"
              @click="emit('delete', o)"
            />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
