import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import CashCollectedChartCard from '../../../backend/app/modules/reports/frontend/components/dashboard/CashCollectedChartCard.vue'
import PaymentMethodsTile from '../../../backend/app/modules/reports/frontend/components/dashboard/PaymentMethodsTile.vue'
import CashCollectedTile from '../../../backend/app/modules/reports/frontend/components/dashboard/CashCollectedTile.vue'
import NewPatientsTile from '../../../backend/app/modules/reports/frontend/components/dashboard/NewPatientsTile.vue'
import AppointmentFunnelTile from '../../../backend/app/modules/reports/frontend/components/dashboard/AppointmentFunnelTile.vue'
import AgingReceivablesCard from '../../../backend/app/modules/reports/frontend/components/dashboard/AgingReceivablesCard.vue'

/**
 * #1936: dashboard clicks opened the detail report on its default month.
 * The chart and the method donut count every payment, so they drill into
 * the payments list; the tiles forward the dashboard's period.
 */
const { navigateTo } = vi.hoisted(() => ({ navigateTo: vi.fn() }))
mockNuxtImport('navigateTo', () => navigateTo)
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useCurrency', () => () => ({ format: (n: number) => `EUR ${Number(n).toFixed(2)}` }))

const period = { from: '2026-01-01', to: '2026-12-27' }

describe('reports dashboard drill-downs keep what was clicked (#1936)', () => {
  it('a chart point opens the payments list on that day', async () => {
    navigateTo.mockClear()
    const w = await mountSuspended(CashCollectedChartCard, {
      props: {
        state: {
          loading: false,
          error: false,
          data: { points: [
            { bucket_start: '2026-03-13', collected: '10', refunded: '0' },
            { bucket_start: '2026-03-14', collected: '50', refunded: '0' }
          ] } as never
        }
      }
    })
    w.findComponent({ name: 'TrendAreaChart' }).vm.$emit('point-click', '2026-03-14')
    expect(navigateTo).toHaveBeenCalledWith({
      path: '/payments',
      query: { date_from: '2026-03-14', date_to: '2026-03-14' }
    })
  })

  it('a method slice opens the payments list for that method and period', async () => {
    navigateTo.mockClear()
    const w = await mountSuspended(PaymentMethodsTile, {
      props: {
        state: { loading: false, error: false, data: [{ method: 'card', total: '50', count: 1 }] as never },
        period
      }
    })
    w.findComponent({ name: 'DonutChart' }).vm.$emit('slice-click', 'card')
    expect(navigateTo).toHaveBeenCalledWith({
      path: '/payments',
      query: { method: 'card', date_from: '2026-01-01', date_to: '2026-12-27' }
    })
  })

  it.each([
    ['Cash collected', CashCollectedTile, '/reports/billing', { loading: false, error: false, data: null, delta: null, spark: [] }],
    ['New patients', NewPatientsTile, '/reports/scheduling', { loading: false, error: false, data: null, delta: null }],
    ['Appointment funnel', AppointmentFunnelTile, '/reports/scheduling', { loading: false, error: false, data: null, delta: null }],
    ['Aging', AgingReceivablesCard, '/reports/billing', { loading: false, error: false, data: null }]
  ])('the %s tile links to its report with the period', async (_name, Tile, path, state) => {
    const w = await mountSuspended(Tile as never, { props: { state, period } })
    const href = w.find('a').attributes('href')
    expect(href).toBe(`${path}?date_from=2026-01-01&date_to=2026-12-27`)
  })
})
