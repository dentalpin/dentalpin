import { describe, expect, it } from 'vitest'
import { clearPendingCounters, listPendingCounters } from '~/composables/usePendingRegistry'
import { PERMISSIONS } from '~/config/permissions'
import { budgetPendingCounter } from '../../module_layers/budget/frontend/utils/pendingCounter'
import registerPendingCounterPlugin from '../../module_layers/budget/frontend/plugins/pending.client'

function parseHref(href: string) {
  const url = new URL(href, 'http://localhost')
  return { path: url.pathname, params: url.searchParams }
}

describe('budget pending counter', () => {
  it('declares its own id, module and permission', () => {
    expect(budgetPendingCounter.id).toBe('budgets')
    expect(budgetPendingCounter.module).toBe('budget')
    expect(budgetPendingCounter.permission).toBe(PERMISSIONS.budget.read)
  })

  it('count and link share status=sent', () => {
    const q = budgetPendingCounter.buildQuery()
    const link = parseHref(q.to)
    const api = parseHref(q.apiUrls[0]!)
    expect(link.path).toBe('/budgets')
    expect(api.path).toBe('/api/v1/budget/budgets')
    expect(link.params.get('status')).toBe('sent')
    expect(api.params.get('status')).toBe('sent')
  })

  it('registers itself on the host registry from its plugin', async () => {
    clearPendingCounters()
    await registerPendingCounterPlugin(useNuxtApp())
    expect(listPendingCounters().map(c => c.id)).toContain('budgets')
    clearPendingCounters()
  })
})
