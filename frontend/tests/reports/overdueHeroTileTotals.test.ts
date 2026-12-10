import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import OverdueHeroTile from '../../../backend/app/modules/reports/frontend/components/home/OverdueHeroTile.vue'

// The overdue rows are capped server-side (2 here); the totals are not.
const rows = [
  { id: 'a', balance_due: '10.00' },
  { id: 'b', balance_due: '10.00' }
]

mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useCurrency', () => () => ({ format: (n: number) => `EUR ${n.toFixed(2)}` }))
// Feeds the real useReports/useHomeReports when module layers are registered.
mockNuxtImport('useApi', () => () => ({
  get: async () => ({ data: rows, total: 201, total_balance_due: '2010.00' })
}))
// CI's frontend-test runs without module layers: stand in for the layer composable.
vi.stubGlobal('useHomeReports', () => ({
  overdue: ref(rows),
  overdueTotal: ref(201),
  overdueBalance: ref(2010),
  overdueLoaded: ref(true),
  loadOverdue: async () => rows
}))

describe('home Overdue tile past the row cap (#1501)', () => {
  it('shows the server count and balance, not the capped rows', async () => {
    const w = await mountSuspended(OverdueHeroTile)
    await flushPromises()
    expect(w.text()).toContain('201')
    expect(w.text()).toContain('EUR 2010.00')
  })
})
