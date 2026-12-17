import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { afterEach, describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { PERMISSIONS } from '~~/app/config/permissions'
import { clearSlots, resolveSlot } from '~~/app/composables/useModuleSlots'
import registerWhatsAppManual from '#module-layers/whatsapp_manual/frontend/plugins/whatsapp-manual.client'

/**
 * #1692: the mobile agenda quick-actions sheet must not open WhatsApp
 * without the patient's consent. Agenda cannot read consent, so the only
 * WhatsApp entry is the manual tray draft, registered by this module and
 * re-checked by the notifications gateway and the tray.
 */

const activeModules = ref<{ name: string }[] | null>([{ name: 'whatsapp_manual' }])
mockNuxtImport('useActiveModulesState', () => () => activeModules)

const SLOT = 'appointment.mobile.quick_actions'
const ENTRY = 'whatsapp_manual.appointment.mobile.quick_actions'

function ids(ctx: unknown, can: (p: string) => boolean = () => true) {
  return resolveSlot(SLOT, ctx, { can }).map(entry => entry.id)
}

describe('whatsapp_manual mobile agenda quick action', () => {
  afterEach(() => {
    clearSlots(SLOT)
    activeModules.value = [{ name: 'whatsapp_manual' }]
  })

  it('offers the tray draft only for a patient with a phone and write permission', async () => {
    const nuxtApp = useNuxtApp()
    await nuxtApp.runWithContext(() => (registerWhatsAppManual as unknown as (app: unknown) => unknown)(nuxtApp))

    const patient = { id: 'synthetic-patient', phone: '+34 600 000 000' }
    expect(ids({ patient })).toContain(ENTRY)
    expect(ids({ patient: { ...patient, phone: null } })).not.toContain(ENTRY)
    expect(ids({ patient: null })).not.toContain(ENTRY)
    expect(ids({ patient }, p => p !== PERMISSIONS.whatsappManual.write)).not.toContain(ENTRY)

    activeModules.value = []
    expect(ids({ patient })).not.toContain(ENTRY)
  })
})
