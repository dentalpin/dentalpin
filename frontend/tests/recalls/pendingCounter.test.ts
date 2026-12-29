import { describe, expect, it } from 'vitest'
import { clearPendingCounters, listPendingCounters } from '~/composables/usePendingRegistry'
import { PERMISSIONS } from '~/config/permissions'
import { recallsPendingCounter } from '../../module_layers/recalls/frontend/utils/pendingCounter'
import registerPendingCounterPlugin from '../../module_layers/recalls/frontend/plugins/pending.client'

function parseHref(href: string) {
  const url = new URL(href, 'http://localhost')
  return { path: url.pathname, params: url.searchParams }
}

describe('recalls pending counter', () => {
  it('declares its own id, module and permission', () => {
    expect(recallsPendingCounter.id).toBe('calls')
    expect(recallsPendingCounter.module).toBe('recalls')
    expect(recallsPendingCounter.permission).toBe(PERMISSIONS.recalls.read)
  })

  it('count and link share overdue=true and status=to_call (no month restriction)', () => {
    const q = recallsPendingCounter.buildQuery()
    const link = parseHref(q.to)
    expect(link.path).toBe('/recalls')
    expect(link.params.get('overdue')).toBe('true')
    expect(link.params.get('month')).toBe('')
    expect(link.params.get('status')).toBe('to_call')
    expect(q.apiUrls).toHaveLength(1)
    const api = parseHref(q.apiUrls[0]!)
    expect(api.path).toBe('/api/v1/recalls/')
    expect(api.params.get('overdue')).toBe(link.params.get('overdue'))
    expect(api.params.get('status')).toBe(link.params.get('status'))
  })

  it('registers itself on the host registry from its plugin', async () => {
    clearPendingCounters()
    await registerPendingCounterPlugin(useNuxtApp())
    expect(listPendingCounters().map(c => c.id)).toContain('calls')
    clearPendingCounters()
  })
})
