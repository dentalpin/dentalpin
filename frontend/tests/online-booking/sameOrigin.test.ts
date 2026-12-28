import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { usePublicBooking } from '#module-layers/online_booking/frontend/composables/usePublicBooking'

const runtime = vi.hoisted(() => ({ apiBaseUrl: '' }))
mockNuxtImport('useRuntimeConfig', () => () => ({ public: { apiBaseUrl: runtime.apiBaseUrl } }))

const clinic = '11111111-1111-4111-8111-111111111111'
const root = `/api/v1/online_booking/public/${clinic}`

afterEach(() => vi.unstubAllGlobals())

describe('public booking API origin', () => {
  it.each(['https://staff.internal.example', 'https://booking.example.org'])(
    'uses page-relative paths with staff API configured as %s', async (staffOrigin) => {
      runtime.apiBaseUrl = staffOrigin
      const fetch = vi.fn().mockResolvedValue({ data: {} })
      vi.stubGlobal('$fetch', fetch)
      const api = usePublicBooking(clinic)
      await api.config()
      await api.availability('2026-12-01', 7, 'checkup')
      await api.createRequest({} as Parameters<typeof api.createRequest>[0])
      await api.confirm('synthetic-token')
      await api.manageMeta('synthetic-token', 'es')
      expect(fetch.mock.calls.map(call => call[0])).toEqual([
        `${root}/config`, `${root}/availability`, `${root}/requests`, `${root}/confirm`, `${root}/appointment/meta`
      ])
      expect(fetch).toHaveBeenLastCalledWith(`${root}/appointment/meta`, expect.objectContaining({
        method: 'POST',
        body: { token: 'synthetic-token', language: 'es' }
      }))
      for (const [, options] of fetch.mock.calls) {
        expect(options.baseURL).toBeUndefined()
        expect(options.credentials).toBe('omit')
      }
      expect(api.challengeUrl).toBe(`${root}/challenge`)
      expect(api.logoUrl).toBe(`${root}/logo`)
      expect(new URL(api.challengeUrl, 'https://booking.example.org').origin).toBe('https://booking.example.org')
    }
  )
})
