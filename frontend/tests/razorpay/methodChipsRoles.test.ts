import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import RazorpayMethodChips from '../../../backend/app/modules/razorpay/frontend/components/RazorpayMethodChips.vue'
import { useRazorpay } from '../../../backend/app/modules/razorpay/frontend/composables/useRazorpay'

// #1909: the chips read the admin-only GET /razorpay/settings, so every
// other role got a 403 and disabled chips although it may collect. The
// fake API below answers like the backend: settings need
// razorpay.settings.read (admin), availability needs payments.record.write.

const PERMS: Record<string, string[]> = {
  admin: ['razorpay.settings.read', 'payments.record.write'],
  dentist: ['payments.record.write'],
  assistant: ['payments.record.write'],
  receptionist: ['payments.record.write']
}
const state = { role: 'admin', available: true }

const { get, api } = vi.hoisted(() => {
  const get = vi.fn()
  return { get, api: () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }) }
})

mockNuxtImport('useApi', () => api)
mockNuxtImport('useI18n', () => () => ({ t: (k: string) => k }))
vi.stubGlobal('useApi', api)
vi.stubGlobal('useRazorpay', useRazorpay)
afterAll(() => vi.unstubAllGlobals())

function forbidden() {
  return Object.assign(new Error('403'), { statusCode: 403, data: { detail: 'Permission denied' } })
}

beforeEach(() => {
  get.mockReset()
  get.mockImplementation(async (url: string) => {
    const perms = PERMS[state.role]!
    if (url === '/api/v1/razorpay/settings') {
      if (!perms.includes('razorpay.settings.read')) throw forbidden()
      return { data: { is_active: state.available, has_key_secret: state.available } }
    }
    if (url === '/api/v1/razorpay/availability') {
      if (!perms.includes('payments.record.write')) throw forbidden()
      return { data: { available: state.available } }
    }
    throw new Error(`unexpected GET ${url}`)
  })
})

async function mountChips() {
  const w = await mountSuspended(RazorpayMethodChips, {
    props: { ctx: { clinic: { country: 'IN' }, selectedId: null, select: vi.fn() } }
  })
  await flushPromises()
  return w.findAll('button.method-chip')
}

describe('Razorpay chips in "Record payment"', () => {
  for (const role of Object.keys(PERMS)) {
    it(`are usable for ${role} when the gateway is configured`, async () => {
      state.role = role
      state.available = true
      const chips = await mountChips()
      expect(chips).toHaveLength(3)
      expect(chips.map(c => c.attributes('disabled') !== undefined)).toEqual([false, false, false])
      expect(get).not.toHaveBeenCalledWith('/api/v1/razorpay/settings')
    })
  }

  it('are disabled with the hint when the gateway is not available', async () => {
    state.role = 'receptionist'
    state.available = false
    const chips = await mountChips()
    expect(chips.map(c => c.attributes('disabled') !== undefined)).toEqual([true, true, true])
    expect(chips[0]!.attributes('title')).toBe('razorpay.collect.notConfiguredHint')
  })
})
