import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import GlobalSearchBox from '~/components/search/GlobalSearchBox.vue'

// The global search box (#1875): debounced, text in the request body only,
// results grouped by type, a click opens the record.

const { post, push } = vi.hoisted(() => ({ post: vi.fn(), push: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get: vi.fn(), post, put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('navigateTo', () => push)
mockNuxtImport('useCurrency', () => () => ({ format: (v: string) => `€${v}` }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  te: (key: string) => key === 'search.groups.patients',
  locale: ref('en')
}))

const RESPONSE = {
  data: {
    available: [
      { key: 'patients', label: 'Patients' },
      { key: 'invoices', label: 'Invoices (server)' }
    ],
    groups: [
      {
        key: 'patients',
        label: 'Patients',
        has_more: false,
        hits: [
          { id: 'p1', title: 'Ana Rodríguez Gil', subtitle: '612000111 · 1984', date: null, amount: null, to: '/patients/p1' }
        ]
      },
      {
        key: 'invoices',
        label: 'Invoices (server)',
        has_more: true,
        hits: [
          { id: 'i1', title: 'Ana Rodríguez Gil', subtitle: 'FAC-2026-0123', date: '2026-12-22', amount: '85.00', to: '/invoices/i1' }
        ]
      }
    ]
  }
}

async function type(wrapper: Awaited<ReturnType<typeof mountSuspended>>, text: string) {
  await wrapper.find('input').setValue(text)
}

beforeEach(() => {
  post.mockReset()
  push.mockReset()
})

describe('GlobalSearchBox', () => {
  it('sends the typed text in the body and groups the answer', async () => {
    post.mockResolvedValue(RESPONSE)
    const wrapper = await mountSuspended(GlobalSearchBox)
    await type(wrapper, 'rodriguez')
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(1), { timeout: 2000 })
    await flushPromises()

    const [path, body] = post.mock.calls[0]!
    expect(path).toBe('/api/v1/search')
    expect(body).toEqual({ q: 'rodriguez' })
    expect(path).not.toContain('rodriguez')

    const text = wrapper.text()
    // Translated group label when the key exists, the server's otherwise.
    expect(text).toContain('search.groups.patients')
    expect(text).toContain('Invoices (server)')
    expect(text).toContain('FAC-2026-0123')
    expect(text).toContain('€85.00')
    expect(text).toContain('search.showMore')
  })

  it('offers one filter button per type the person can search', async () => {
    post.mockResolvedValue(RESPONSE)
    const wrapper = await mountSuspended(GlobalSearchBox)
    await type(wrapper, 'rodriguez')
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(1), { timeout: 2000 })
    await flushPromises()
    const chips = wrapper.findAll('[aria-pressed]')
    // "All" plus the two permitted types, nothing else.
    expect(chips).toHaveLength(3)
    expect(wrapper.text()).not.toContain('search.groups.payments')
  })

  it('"show more" asks the server for that type only, text still in the body', async () => {
    post.mockResolvedValue(RESPONSE)
    const wrapper = await mountSuspended(GlobalSearchBox)
    await type(wrapper, 'rodriguez')
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(1), { timeout: 2000 })
    await flushPromises()
    const more = wrapper.findAll('button').find(b => b.text().includes('search.showMore'))!
    await more.trigger('click')
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(2), { timeout: 2000 })
    const [path, body] = post.mock.calls[1]!
    expect(path).toBe('/api/v1/search')
    expect(body).toEqual({ q: 'rodriguez', group: 'invoices' })
  })

  it('does not search for fewer than two characters', async () => {
    const wrapper = await mountSuspended(GlobalSearchBox)
    await type(wrapper, 'r')
    await new Promise(resolve => setTimeout(resolve, 400))
    expect(post).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('search.hint')
  })

  it('opens the record on click and clears what was typed', async () => {
    post.mockResolvedValue(RESPONSE)
    const wrapper = await mountSuspended(GlobalSearchBox)
    await type(wrapper, 'rodriguez')
    await vi.waitFor(() => expect(post).toHaveBeenCalled(), { timeout: 2000 })
    await flushPromises()

    await wrapper.findAll('[role="option"] button')[0]!.trigger('click')
    expect(push).toHaveBeenCalledWith('/patients/p1')
    expect((wrapper.find('input').element as HTMLInputElement).value).toBe('')
  })

  it('shows a message when nothing matches', async () => {
    post.mockResolvedValue({ data: { groups: [] } })
    const wrapper = await mountSuspended(GlobalSearchBox)
    await type(wrapper, 'zzzz')
    await vi.waitFor(() => expect(post).toHaveBeenCalled(), { timeout: 2000 })
    await flushPromises()
    expect(wrapper.text()).toContain('search.empty')
  })
})
