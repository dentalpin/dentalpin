<script setup lang="ts">
import type { PendingCounterTone } from '~/composables/usePendingCounters'

defineProps<{ ctx?: unknown }>()

const { t } = useI18n()
const { currentClinic } = useClinicState()
const active = useActiveModulesState()
const { counters, eligibleSources, hasErrors, loading, loaded, allZero, refresh } = usePendingCounters()

const activeSignature = computed(() =>
  (active.value ?? []).map(m => m.name).sort().join(',')
)

// Refetch on every mount so navigating back to Home never serves stale counts (#1561).
onMounted(() => {
  void refresh()
})

watch(
  [() => currentClinic.value?.id, activeSignature],
  () => {
    void refresh()
  }
)

function countColorClass(count: number, tone: PendingCounterTone): string {
  if (count === 0) return 'text-muted'
  if (tone === 'danger') return 'text-error'
  if (tone === 'warning') return 'text-warning'
  return 'text-default'
}
</script>

<template>
  <SectionCard
    v-if="(loading && !loaded && eligibleSources.length > 0) || counters.length > 0 || hasErrors"
    icon="i-lucide-list-checks"
    icon-role="primary"
    :title="t('dashboard.pending.title')"
  >
    <div
      v-if="loading && !loaded"
      class="grid grid-cols-2 gap-2.5 sm:grid-cols-3"
    >
      <USkeleton
        v-for="src in eligibleSources"
        :key="src.id"
        class="h-16 w-full rounded-lg"
      />
    </div>

    <div
      v-else
      class="space-y-3"
    >
      <div
        v-if="allZero"
        data-testid="pending-all-caught-up"
        class="flex items-center gap-2 rounded-lg border border-default bg-elevated/50 px-3 py-2 text-sm text-muted"
      >
        <UIcon
          name="i-lucide-check-circle-2"
          class="size-4 shrink-0 text-success"
        />
        <span>{{ t('dashboard.pending.allCaughtUp') }}</span>
      </div>

      <div
        v-else-if="hasErrors"
        data-testid="pending-partial-error"
        class="flex items-center gap-2 rounded-lg border border-default bg-elevated/50 px-3 py-2 text-sm text-muted"
      >
        <UIcon
          name="i-lucide-alert-circle"
          class="size-4 shrink-0 text-warning"
        />
        <span>{{ t('dashboard.pending.partialError') }}</span>
      </div>

      <div
        v-if="counters.length > 0"
        class="grid grid-cols-2 gap-2.5 sm:grid-cols-3"
      >
        <NuxtLink
          v-for="item in counters"
          :key="item.id"
          :to="item.to"
          :data-testid="`pending-counter-${item.id}`"
          :data-zero="item.count === 0 ? 'true' : 'false'"
          :aria-label="`${t(item.labelKey)}: ${item.count}`"
          class="group flex flex-col justify-between gap-1.5 rounded-lg border border-default p-3 transition-colors focus-visible:outline-2 focus-visible:outline-primary focus-visible:outline-offset-2"
          :class="item.count === 0
            ? 'bg-default/40 opacity-60 hover:opacity-90 hover:bg-elevated/40'
            : 'bg-default hover:border-primary/50 hover:bg-elevated/60'"
        >
          <div class="flex items-center justify-between gap-2">
            <span
              class="text-h2 font-semibold leading-none tnum"
              :class="countColorClass(item.count, item.tone)"
            >
              {{ item.count }}
            </span>
            <UIcon
              :name="item.icon"
              class="size-4 shrink-0 text-muted transition-colors group-hover:text-primary"
            />
          </div>
          <span class="text-caption leading-snug text-muted line-clamp-2">
            {{ t(item.labelKey) }}
          </span>
        </NuxtLink>
      </div>
    </div>
  </SectionCard>
</template>
