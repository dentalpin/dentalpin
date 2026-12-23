import { beforeEach, describe, expect, it } from 'vitest'
import notificationsSlots from '#module-layers/notifications/frontend/plugins/slots.client'
import { resolveSlot } from '~~/app/composables/useModuleSlots'

beforeEach(async () => {
  const nuxtApp = useNuxtApp()
  await nuxtApp.runWithContext(() => (notificationsSlots as unknown as (app: unknown) => unknown)(nuxtApp))
})

describe('messages module navigation badge slot', () => {
  it('registers the navigation failed-count overlay gated on logs.read', () => {
    const canAll = () => true
    const canNone = () => false

    const overlays = resolveSlot('app.overlays', {}, { can: canAll })
    expect(overlays.some(entry => entry.id === 'notifications.navigation-failed-count')).toBe(true)
    expect(
      resolveSlot('app.overlays', {}, { can: canNone })
        .some(entry => entry.id === 'notifications.navigation-failed-count')
    ).toBe(false)
  })
})
