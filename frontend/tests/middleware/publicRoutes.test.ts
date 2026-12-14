import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import type { RouteLocationNormalized } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import auth from '../../app/middleware/auth.global'
import moduleGate from '../../app/middleware/module-gate.global'

const { init, ensureLoaded, navigate } = vi.hoisted(() => ({
  init: vi.fn(), ensureLoaded: vi.fn(), navigate: vi.fn()
}))
mockNuxtImport('useAuth', () => () => ({
  init, isAuthenticated: { value: false }, hasSession: { value: true }
}))
mockNuxtImport('useActiveModulesState', () => () => ({ value: null }))
mockNuxtImport('useModules', () => () => ({ ensureLoaded }))
mockNuxtImport('navigateTo', () => navigate)

const route = (path: string) => ({ path } as RouteLocationNormalized)

describe('public patient navigation', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.clearAllMocks()
  })

  it.each(['booking', 'push', 'budget', 'check-in', 'consent'])('skips staff requests for %s', async (page) => {
    const fetch = vi.fn()
    vi.stubGlobal('$fetch', fetch)
    const to = route(`/p/${page}/example`)
    await auth(to, route('/'))
    await moduleGate(to, route('/'))
    expect(init).not.toHaveBeenCalled()
    expect(ensureLoaded).not.toHaveBeenCalled()
    expect(fetch).not.toHaveBeenCalled()
    expect(navigate).not.toHaveBeenCalled()
  })

  it.each(['/login', '/patients', '/p/booking-admin'])('keeps first-run redirects on %s', async (path) => {
    const fetch = vi.fn().mockResolvedValue({ data: { initialized: false } })
    vi.stubGlobal('$fetch', fetch)
    await auth(route(path), route('/'))
    expect(init).toHaveBeenCalled()
    expect(fetch).toHaveBeenCalledWith('/api/v1/auth/setup/status', expect.anything())
    expect(navigate).toHaveBeenCalledWith('/setup')
  })
})
