import { describe, expect, it } from 'vitest'
import { clearPendingCounters, listPendingCounters } from '~/composables/usePendingRegistry'
import { PERMISSIONS } from '~/config/permissions'
import { onlineBookingPendingCounter } from '../../module_layers/online_booking/frontend/utils/pendingCounter'
import registerPendingCounterPlugin from '../../module_layers/online_booking/frontend/plugins/pending.client'

describe('online_booking pending counter', () => {
  it('declares its own id, module and permission', () => {
    expect(onlineBookingPendingCounter.id).toBe('onlineRequests')
    expect(onlineBookingPendingCounter.module).toBe('online_booking')
    expect(onlineBookingPendingCounter.permission).toBe(PERMISSIONS.onlineBooking.read)
  })

  it('links to the default pending inbox and counts with the dedicated endpoint', () => {
    const q = onlineBookingPendingCounter.buildQuery()
    expect(q.to).toBe('/online-booking')
    expect(q.responseShape).toBe('count')
    expect(q.apiUrls).toEqual(['/api/v1/online_booking/requests/count'])
  })

  it('registers itself on the host registry from its plugin', async () => {
    clearPendingCounters()
    await registerPendingCounterPlugin(useNuxtApp())
    expect(listPendingCounters().map(c => c.id)).toContain('onlineRequests')
    clearPendingCounters()
  })
})
