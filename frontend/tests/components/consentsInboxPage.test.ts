import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ConsentsPage from '../../module_layers/documents/frontend/pages/consents/index.vue'

const state = vi.hoisted(() => ({ rows: [] as unknown[], counts: { missing: 0, pending: 0, signed: 0, revoked: 0 } }))
const get = vi.fn(async (path: string) => {
  if (path.includes('/consents/inbox/summary')) return { data: state.counts }
  if (path.includes('/consents/inbox')) return { data: state.rows, total: state.rows.length, page: 1, page_size: 20 }
  if (path.endsWith('/auth/professionals')) return { data: [] }
  return { data: [] }
})
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), delete: vi.fn(), raw: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true, canAny: () => true, isAdmin: ref(true) }))

const ROW = {
  key: 'a1:t1',
  status: 'missing',
  patient: { id: 'p1', name: 'Paciente Sintético', age: 9, is_minor: true },
  treatment: { id: 'c1', name: 'Endodoncia' },
  appointment: { id: 'a1', start: '2026-12-24T09:00:00Z' },
  template: { id: 't1', title: 'Endodoncia' },
  professional: { id: 'u1', name: 'Marian Ejemplo' },
  document: null
}

beforeEach(() => {
  get.mockClear()
  state.rows = []
  state.counts = { missing: 0, pending: 0, signed: 0, revoked: 0 }
})

describe('consents inbox page', () => {
  it('shows the counters and the missing rows with a minor marker, starting on Faltan', async () => {
    state.rows = [ROW]
    state.counts = { missing: 1, pending: 2, signed: 3, revoked: 4 }
    const wrapper = await mountSuspended(ConsentsPage)
    await flushPromises()
    try {
      expect(wrapper.get('[data-testid="consents-count-missing"]').text()).toBe('1')
      expect(wrapper.get('[data-testid="consents-count-revoked"]').text()).toBe('4')
      expect(wrapper.find('[data-testid="consent-row-missing"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="consent-row-minor"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="consent-action-prepare"]').exists()).toBe(true)
      expect(get.mock.calls.some(([p]) => String(p).includes('status=missing'))).toBe(true)
    } finally { wrapper.unmount() }
  })

  it('switches tab and reloads with the chosen status', async () => {
    const wrapper = await mountSuspended(ConsentsPage)
    await flushPromises()
    try {
      await wrapper.get('[data-testid="consents-tile-signed"]').trigger('click')
      await flushPromises()
      expect(get.mock.calls.some(([p]) => String(p).includes('inbox?status=signed'))).toBe(true)
    } finally { wrapper.unmount() }
  })

  it('shows the empty state when there is nothing to do', async () => {
    const wrapper = await mountSuspended(ConsentsPage)
    await flushPromises()
    try {
      expect(wrapper.find('[data-testid="consents-empty"]').exists()).toBe(true)
    } finally { wrapper.unmount() }
  })
})
