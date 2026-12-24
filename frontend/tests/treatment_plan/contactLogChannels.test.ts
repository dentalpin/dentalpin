import { mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, describe, expect, it } from 'vitest'
import ContactLogModal from '../../module_layers/treatment_plan/frontend/components/clinical/modals/ContactLogModal.vue'

// #1760: the "Log contact" channel select used a hardcoded Spanish map, so
// every locale showed "Llamada" / "En clínica" / "Otro".

const VALUES = ['call', 'whatsapp', 'email', 'in_person', 'other']

async function channelItems(locale: string) {
  await useNuxtApp().$i18n.setLocale(locale)
  const w = await mountSuspended(ContactLogModal, { props: { open: true } })
  await flushPromises()
  const items = w.findComponent({ name: 'USelect' }).props('items') as { value: string, label: string }[]
  w.unmount()
  return items
}

describe('ContactLogModal channel labels (#1760)', () => {
  afterAll(async () => {
    await useNuxtApp().$i18n.setLocale('en')
  })

  it('labels the channels in English and keeps the stored values', async () => {
    const items = await channelItems('en')
    expect(items.map(i => i.value)).toEqual(VALUES)
    expect(items.map(i => i.label)).toEqual(['Call', 'WhatsApp', 'Email', 'In person', 'Other'])
  })

  it('labels the channels in Spanish', async () => {
    const items = await channelItems('es')
    expect(items.map(i => i.value)).toEqual(VALUES)
    expect(items.map(i => i.label)).toEqual(['Llamada', 'WhatsApp', 'Email', 'En clínica', 'Otro'])
  })
})
