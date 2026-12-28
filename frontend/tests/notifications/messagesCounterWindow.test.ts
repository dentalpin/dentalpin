import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import MessagesLogView from '#module-layers/notifications/frontend/components/messages/MessagesLogView.vue'

// #1946: "Failed (last 30 days)" and "Skipped by consent (30 days)" count the
// summary's window, but a click set only the status filter, so the list
// showed every failed message ever. A counter click carries the window
// (`since`) into the date filter; "Pending now" has no window.

const SINCE = '2026-11-27'
const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

beforeEach(() => {
  get.mockReset()
  get.mockImplementation(async (url: string) => {
    if (String(url).startsWith('/api/v1/notifications/logs/summary')) {
      return {
        data: {
          days: 30,
          since: SINCE,
          failed: 1,
          failed_last_7_days: 1,
          pending: 0,
          skipped_consent: 1,
          total: 2,
          by_status: { failed: 1, skipped: 1 }
        }
      }
    }
    return { data: [], total: 0, page: 1, page_size: 20 }
  })
})

function lastListQuery(): URLSearchParams {
  const urls = get.mock.calls
    .map(([url]) => String(url))
    .filter(url => url.startsWith('/api/v1/notifications/logs?'))
  return new URLSearchParams(urls.at(-1)!.split('?')[1])
}

describe('Messages header counters open the rows they counted (#1946)', () => {
  it('failed counter lists failed messages from the window start', async () => {
    const wrapper = await mountSuspended(MessagesLogView)
    await flushPromises()
    await wrapper.find('[data-testid="counter-failed"]').trigger('click')
    await flushPromises()

    const q = lastListQuery()
    expect(q.get('status')).toBe('failed')
    expect(q.get('date_from')).toBe(SINCE)
    expect(q.get('date_to')).toBeNull()
    wrapper.unmount()
  })

  it('consent counter lists consent skips from the window start', async () => {
    const wrapper = await mountSuspended(MessagesLogView)
    await flushPromises()
    await wrapper.find('[data-testid="counter-consent"]').trigger('click')
    await flushPromises()

    const q = lastListQuery()
    expect(q.get('status')).toBe('skipped')
    expect(q.get('skip_category')).toBe('consent')
    expect(q.get('date_from')).toBe(SINCE)
    wrapper.unmount()
  })

  it('pending counter clears the window again', async () => {
    const wrapper = await mountSuspended(MessagesLogView)
    await flushPromises()
    await wrapper.find('[data-testid="counter-failed"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="counter-pending"]').trigger('click')
    await flushPromises()

    const q = lastListQuery()
    expect(q.get('status')).toBe('pending')
    expect(q.get('date_from')).toBeNull()
    wrapper.unmount()
  })
})
