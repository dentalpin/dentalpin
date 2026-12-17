import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import AccountingExportPage from '../../module_layers/accounting_export/frontend/pages/accounting-export.vue'

/**
 * #1674: after a preview, changing the period left the old preview on
 * screen and Download enabled, and Download sent the new period. The ZIP
 * then held other invoices than the counters the user had checked.
 */
const { get, raw } = vi.hoisted(() => ({ get: vi.fn(), raw: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, raw, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

const PREVIEW = {
  invoice_count: 42,
  payment_count: 3,
  total_base: '100.00',
  total_cuota: '0.00',
  total: '100.00',
  sample_invoices: [],
  sample_payments: []
}

// Shallow mount stubs every component without its slots; the buttons and
// counters live inside UCard / UFormField, so those render their slot.
const SlotStub = defineComponent({ setup: (_, { slots }) => () => h('div', slots.default?.()) })
const mountOpts = { shallow: true, global: { stubs: { UCard: SlotStub, UFormField: SlotStub } } }

function button(wrapper: Awaited<ReturnType<typeof mountSuspended>>, icon: string) {
  return wrapper.findAllComponents({ name: 'UButton' }).find(b => b.props('icon') === icon)!
}

function params(url: string) {
  const sp = new URL(url, 'http://x').searchParams
  return { from: sp.get('date_from'), to: sp.get('date_to') }
}

describe('Accounting export: Download matches the preview (#1674)', () => {
  beforeEach(() => {
    get.mockReset()
    get.mockResolvedValue({ data: PREVIEW })
    raw.mockReset()
    raw.mockResolvedValue({ ok: true, blob: () => Promise.resolve(new Blob(['x'])) })
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
  })
  afterEach(() => vi.restoreAllMocks())

  it('changing the period clears the preview and disables Download', async () => {
    const wrapper = await mountSuspended(AccountingExportPage, mountOpts)

    await button(wrapper, 'i-lucide-eye').vm.$emit('click')
    await flushPromises()
    expect(get).toHaveBeenCalledTimes(1)
    const previewed = params(get.mock.calls[0]![0] as string)
    expect(button(wrapper, 'i-lucide-download').props('disabled')).toBe(false)
    expect(wrapper.text()).toContain('42')

    await wrapper.findComponent({ name: 'USelect' }).vm.$emit('update:modelValue', 'currentQuarter')
    await flushPromises()

    expect(button(wrapper, 'i-lucide-download').props('disabled')).toBe(true)
    expect(wrapper.text()).not.toContain('42')

    // Back to the previewed period: still needs a fresh preview, then the
    // download carries exactly the previewed range.
    await wrapper.findComponent({ name: 'USelect' }).vm.$emit('update:modelValue', 'previousMonth')
    await button(wrapper, 'i-lucide-eye').vm.$emit('click')
    await flushPromises()
    await button(wrapper, 'i-lucide-download').vm.$emit('click')
    await flushPromises()
    expect(raw).toHaveBeenCalledTimes(1)
    expect(params(raw.mock.calls[0]![0] as string)).toEqual(previewed)
    wrapper.unmount()
  })

  it('drops a preview answer that arrives after the period changed', async () => {
    let resolve!: (v: unknown) => void
    get.mockImplementationOnce(() => new Promise((r) => {
      resolve = r
    }))
    const wrapper = await mountSuspended(AccountingExportPage, mountOpts)

    await button(wrapper, 'i-lucide-eye').vm.$emit('click')
    await wrapper.findComponent({ name: 'USelect' }).vm.$emit('update:modelValue', 'currentQuarter')
    resolve({ data: PREVIEW })
    await flushPromises()

    expect(button(wrapper, 'i-lucide-download').props('disabled')).toBe(true)
    expect(wrapper.text()).not.toContain('42')
    wrapper.unmount()
  })
})
