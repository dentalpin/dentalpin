import { describe, expect, it } from 'vitest'
import { clearPendingCounters, listPendingCounters } from '~/composables/usePendingRegistry'
import { PERMISSIONS } from '~/config/permissions'
import { notificationsPendingCounter, failedMessagesDateFrom } from '../../module_layers/notifications/frontend/utils/pendingCounter'
import registerPendingCounterPlugin from '../../module_layers/notifications/frontend/plugins/pending.client'

function parseHref(href: string) {
  const url = new URL(href, 'http://localhost')
  return { path: url.pathname, params: url.searchParams }
}

describe('notifications pending counter', () => {
  it('declares its own id, module and permission', () => {
    expect(notificationsPendingCounter.id).toBe('failedMessages')
    expect(notificationsPendingCounter.module).toBe('notifications')
    expect(notificationsPendingCounter.permission).toBe(PERMISSIONS.notifications.logsRead)
  })

  it('count and link share status=failed and the exact same date_from; the count is outbound', () => {
    const q = notificationsPendingCounter.buildQuery({ timeZone: 'Europe/Madrid' })
    const link = parseHref(q.to)
    const api = parseHref(q.apiUrls[0]!)
    expect(link.path).toBe('/messages')
    expect(link.params.get('status')).toBe('failed')
    expect(link.params.get('date_from')).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    expect(api.path).toBe('/api/v1/notifications/logs')
    expect(api.params.get('status')).toBe('failed')
    expect(api.params.get('date_from')).toBe(link.params.get('date_from'))
    expect(api.params.get('direction')).toBe('outbound')
  })

  it('looks back seven days in clinic time', () => {
    const now = new Date('2026-12-28T12:00:00')
    expect(failedMessagesDateFrom('Europe/Madrid', now)).toBe('2026-12-21')
  })

  it('registers itself on the host registry from its plugin', async () => {
    clearPendingCounters()
    await registerPendingCounterPlugin(useNuxtApp())
    expect(listPendingCounters().map(c => c.id)).toContain('failedMessages')
    clearPendingCounters()
  })
})
