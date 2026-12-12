<script setup lang="ts">
defineProps<{ ctx?: unknown }>()

const { t } = useI18n()
const { overdueTotal, overdueBalance, overdueLoaded, loadOverdue } = useHomeReports()
const pending = computed(() => !overdueLoaded.value)

// Refetch on every mount: Home has no <KeepAlive>, and the shared state
// outlives navigation. The cached totals stay on screen while it loads.
onMounted(() => {
  loadOverdue()
})

// Server totals: the row list is capped, the tile must not be (#1501).
const total = computed(() => overdueTotal.value)
const balance = computed(() => overdueBalance.value)

const surfaceClass = computed(() =>
  total.value === 0 ? 'bg-surface ring-1 ring-[var(--color-border)] shadow-[var(--shadow-sm)]' : 'alert-surface-danger'
)

const { format: formatMoney } = useCurrency()
</script>

<template>
  <NuxtLink
    to="/invoices?filter=overdue"
    class="block rounded-token-lg px-4 py-3 transition-[box-shadow] hover:ring-1 hover:ring-[var(--color-border-strong)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-primary)]"
    :class="surfaceClass"
  >
    <div class="flex items-center justify-between mb-1">
      <p
        class="text-caption"
        :class="total === 0 ? 'text-subtle' : 'opacity-75'"
      >
        {{ t('dashboard.overdue.title') }}
      </p>
      <UIcon
        name="i-lucide-alert-triangle"
        class="w-4 h-4"
        :class="total === 0 ? 'text-subtle' : 'opacity-75'"
      />
    </div>

    <USkeleton
      v-if="pending"
      class="h-8 w-16 mb-2"
    />
    <p
      v-else
      class="text-display tnum"
      :class="total === 0 ? 'text-default' : ''"
    >
      {{ total }}
    </p>

    <p
      v-if="!pending && total > 0"
      class="text-caption tnum opacity-75 mt-1"
    >
      {{ formatMoney(balance) }}
    </p>
    <p
      v-else-if="!pending"
      class="text-caption text-subtle mt-1"
    >
      {{ t('dashboard.overdue.empty') }}
    </p>
  </NuxtLink>
</template>
