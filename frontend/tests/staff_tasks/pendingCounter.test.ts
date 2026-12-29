import { describe, expect, it } from 'vitest'
import { clearPendingCounters, listPendingCounters } from '~/composables/usePendingRegistry'
import { PERMISSIONS } from '~/config/permissions'
import { staffTasksPendingCounter } from '../../module_layers/staff_tasks/frontend/utils/pendingCounter'
import registerPendingCounterPlugin from '../../module_layers/staff_tasks/frontend/plugins/pending.client'

function parseHref(href: string) {
  const url = new URL(href, 'http://localhost')
  return { path: url.pathname, params: url.searchParams }
}

describe('staff_tasks pending counter', () => {
  it('declares its own id, module and permission', () => {
    expect(staffTasksPendingCounter.id).toBe('openTasks')
    expect(staffTasksPendingCounter.module).toBe('staff_tasks')
    expect(staffTasksPendingCounter.permission).toBe(PERMISSIONS.staffTasks.read)
  })

  it('count and link share status=open', () => {
    const q = staffTasksPendingCounter.buildQuery()
    const link = parseHref(q.to)
    const api = parseHref(q.apiUrls[0]!)
    expect(link.path).toBe('/tasks')
    expect(link.params.get('status')).toBe('open')
    expect(api.path).toBe('/api/v1/staff_tasks/')
    expect(api.params.get('task_status')).toBe(link.params.get('status'))
  })

  it('registers itself on the host registry from its plugin', async () => {
    clearPendingCounters()
    await registerPendingCounterPlugin(useNuxtApp())
    expect(listPendingCounters().map(c => c.id)).toContain('openTasks')
    clearPendingCounters()
  })
})
