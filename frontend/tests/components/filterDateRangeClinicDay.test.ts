/**
 * FilterDateRange presets count from the clinic's today, not the device's.
 * The API cuts date_from / date_to on the clinic day, so a browser ahead of
 * the clinic used to ask for the clinic's tomorrow ("Today") or next month
 * ("This month").
 */
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { FilterDateRange } from '#components'

const { clinic } = vi.hoisted(() => ({
  clinic: { value: { timezone: 'America/New_York' } as { timezone?: string } | null }
}))

mockNuxtImport('useI18n', () => () => ({ t: (k: string) => k, locale: ref('en') }))
mockNuxtImport('useClinicState', () => () => ({ currentClinic: ref(clinic.value) }))

const TZ = process.env.TZ

afterEach(() => {
  vi.useRealTimers()
  process.env.TZ = TZ
  clinic.value = { timezone: 'America/New_York' }
})

async function pick(preset: string) {
  const w = await mountSuspended(FilterDateRange, {
    props: { modelValue: { from: null, to: null } },
    global: { stubs: { UPopover: { template: '<div><slot /><slot name="content" /></div>' } } }
  })
  await w.findAll('button').find(b => b.text() === `lists.datePreset.${preset}`)!.trigger('click')
  await w.findAll('button').find(b => b.text() === 'lists.filter.apply')!.trigger('click')
  return w.emitted('update:modelValue')!.at(-1)![0]
}

describe('FilterDateRange presets use the clinic day', () => {
  // 2026-12-31T23:30Z = 18:30 on Dec 31 in New York, 00:30 on Jan 1 in Madrid.
  const NOW = new Date('2026-12-31T23:30:00Z')

  it.each([
    ['today', { from: '2026-12-31', to: '2026-12-31' }],
    ['last7', { from: '2026-12-25', to: '2026-12-31' }],
    ['thisMonth', { from: '2026-12-01', to: '2026-12-31' }],
    ['thisQuarter', { from: '2026-10-01', to: '2026-12-31' }],
    ['thisYear', { from: '2026-01-01', to: '2026-12-31' }]
  ])('%s from a Madrid browser for a New York clinic', async (preset, expected) => {
    process.env.TZ = 'Europe/Madrid'
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    expect(await pick(preset)).toEqual(expected)
  })

  it('falls back to the device day when the clinic has no timezone', async () => {
    clinic.value = null
    process.env.TZ = 'Europe/Madrid'
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    expect(await pick('today')).toEqual({ from: '2027-01-01', to: '2027-01-01' })
  })
})
