<script setup lang="ts">
import KpiTile from './KpiTile.vue'
import type { PaymentsSummaryReport } from '../../composables/useReports'
import { periodLink, type ReportPeriod } from '../../composables/reportPeriod'

interface Props {
  state: {
    loading: boolean
    error: boolean
    data: PaymentsSummaryReport | null
    delta: number | null
    spark: number[]
  }
  /** Dashboard period, forwarded to the detail report. */
  period?: ReportPeriod
}

const props = defineProps<Props>()
const { t } = useI18n()
const { format } = useCurrency()

const value = computed(() => {
  const d = props.state.data
  if (!d) return '—'
  return format(parseFloat(d.net_collected))
})

const hint = computed(() => {
  const d = props.state.data
  if (!d) return undefined
  return t('reports.dashboard.kpi.cashCollectedHint', { count: d.payment_count })
})

const isEmpty = computed(() => !props.state.loading && !props.state.data)
const detailLink = computed(() => periodLink('/reports/billing', props.period))
</script>

<template>
  <KpiTile
    :title="t('reports.dashboard.kpi.cashCollected')"
    icon="i-lucide-banknote"
    severity="success"
    :to="detailLink"
    :loading="state.loading"
    :empty="isEmpty"
    :value="value"
    :hint="hint"
    :sparkline-points="state.spark"
    sparkline-tone="success"
    :delta="state.delta"
    :delta-label="t('reports.dashboard.vsPrev')"
  >
    <template #empty>
      {{ t('reports.dashboard.empty.noData') }}
    </template>
  </KpiTile>
</template>
