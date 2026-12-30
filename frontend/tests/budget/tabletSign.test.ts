import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import BudgetTabletSignModal from '#module-layers/budget/frontend/components/budget/BudgetTabletSignModal.vue'
import PublicBudgetTabletSignPage from '#module-layers/budget/frontend/pages/p/budget-sign/index.vue'

const { apiGet, toastAdd, createTabletSignLink, fetchMock } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  toastAdd: vi.fn(),
  createTabletSignLink: vi.fn(),
  fetchMock: vi.fn()
}))

mockNuxtImport('useApi', () => () => ({ get: apiGet, post: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: toastAdd }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('es'),
  loadLocaleMessages: vi.fn().mockResolvedValue(undefined)
}))
mockNuxtImport('useRuntimeConfig', () => () => ({
  public: { apiBaseUrl: 'http://localhost:18047' }
}))
vi.stubGlobal('useBudgets', () => ({ createTabletSignLink }))

const SignatureCanvasStub = defineComponent({
  name: 'SignatureCanvas',
  props: { modelValue: { type: String, default: null } },
  emits: ['update:modelValue'],
  setup(props, { emit, expose }) {
    expose({ clear: () => emit('update:modelValue', null) })
    return () => h('div', { 'data-testid': 'signature-canvas-stub' }, [
      h('span', { 'data-testid': 'sig-value' }, props.modelValue || ''),
      h('button', {
        'type': 'button',
        'data-testid': 'draw-stroke',
        'onClick': () => emit('update:modelValue', 'data:image/png;base64,FAKEPNG')
      }, 'draw')
    ])
  }
})

const UModalStub = defineComponent({
  props: { open: { type: Boolean, default: false } },
  setup(props, { slots }) {
    return () => props.open ? h('div', { 'data-testid': 'modal-open' }, [slots.body?.(), slots.footer?.()]) : null
  }
})

function makeBudget(dob: string) {
  return {
    id: 'b-1',
    clinic_id: 'c-1',
    patient_id: 'p-1',
    budget_number: 'PRES-2026-0001',
    version: 1,
    status: 'draft' as const,
    valid_from: '2026-12-01',
    valid_until: '2027-01-15',
    created_by: 'u-1',
    subtotal: 200,
    total_discount: 0,
    total_tax: 0,
    total: 200,
    created_at: '2026-12-01T10:00:00Z',
    updated_at: '2026-12-01T10:00:00Z',
    items: [],
    signatures: [],
    patient: {
      id: 'p-1',
      first_name: 'Sofía',
      last_name: 'Paciente',
      date_of_birth: dob
    }
  }
}

describe('BudgetTabletSignModal', () => {
  let wrapper: VueWrapper | undefined

  beforeEach(() => {
    vi.useFakeTimers()
    apiGet.mockReset()
    toastAdd.mockReset()
    createTabletSignLink.mockReset()
  })

  afterEach(() => {
    wrapper?.unmount()
    vi.useRealTimers()
  })

  it('defaults to patient for adults and creates link with polling', async () => {
    createTabletSignLink.mockResolvedValue({
      token: 'tok-abc',
      url: 'http://localhost:3047/p/budget-sign#tok-abc',
      qr_data_url: 'data:image/png;base64,QR',
      expires_at: new Date(Date.now() + 30 * 60_000).toISOString(),
      signer_name: 'Sofía Paciente',
      relationship_to_patient: 'patient',
      signer_id_document: null
    })
    apiGet.mockResolvedValue({ data: { status: 'accepted' } })

    wrapper = await mountSuspended(BudgetTabletSignModal, {
      props: { open: false, budget: makeBudget('1990-04-10') as never },
      global: { stubs: { UModal: UModalStub } }
    })
    await wrapper.setProps({ open: true })
    await flushPromises()

    expect(wrapper.find('[data-testid="tablet-sign-minor-notice"]').exists()).toBe(false)
    await wrapper.get('[data-testid="create-tablet-sign-link"]').trigger('click')
    await flushPromises()

    expect(createTabletSignLink).toHaveBeenCalledWith('b-1', {
      relationship_to_patient: 'patient',
      signer_name: 'Sofía Paciente',
      signer_id_document: null,
      locale: 'es'
    })
    expect(wrapper.find('[data-testid="open-on-this-tablet"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="tablet-sign-qr"]').exists()).toBe(true)

    // Advance 5 s poll tick -> detects accepted status and emits signed
    await vi.advanceTimersByTimeAsync(5000)
    await flushPromises()
    expect(wrapper.emitted('signed')).toBeTruthy()
    expect(toastAdd).toHaveBeenCalled()
  })

  it('defaults to guardian and shows minor notice for patients under 18', async () => {
    apiGet.mockRejectedValue(new Error('not installed'))
    const minorDob = `${new Date().getFullYear() - 10}-06-15`

    wrapper = await mountSuspended(BudgetTabletSignModal, {
      props: { open: false, budget: makeBudget(minorDob) as never },
      global: { stubs: { UModal: UModalStub } }
    })
    await wrapper.setProps({ open: true })
    await flushPromises()

    expect(wrapper.find('[data-testid="tablet-sign-minor-notice"]').exists()).toBe(true)
    const createBtn = wrapper.get('[data-testid="create-tablet-sign-link"]')
    expect(createBtn.attributes('disabled')).toBeDefined()
  })
})

describe('Public tablet budget signing page (/p/budget-sign)', () => {
  let wrapper: VueWrapper | undefined
  const originalFetch = globalThis.$fetch

  beforeEach(() => {
    fetchMock.mockReset()
    ;(globalThis as unknown as { $fetch: unknown }).$fetch = fetchMock
  })

  afterEach(() => {
    wrapper?.unmount()
    ;(globalThis as unknown as { $fetch: unknown }).$fetch = originalFetch
    window.location.hash = ''
  })

  it('preserves signature on transient submit error and shows thank-you with no exit links on success', async () => {
    window.location.hash = '#valid-token-123'
    fetchMock.mockResolvedValueOnce({
      data: {
        clinic_name: 'Clínica Demo',
        clinic_logo: null,
        clinic_currency: 'EUR',
        patient_name: 'Sofía Paciente',
        budget_number: 'PRES-2026-0001',
        version: 1,
        valid_until: '2027-01-15',
        items: [
          {
            treatment_name: 'Ortodoncia mensual',
            tooth_number: null,
            quantity: 6,
            unit_price: '120.00',
            line_total: '720.00',
            net_line_total: '720.00',
            is_recurring: true
          }
        ],
        subtotal: '720.00',
        total_discount: '0.00',
        total_tax: '0.00',
        total: '720.00',
        has_installments: true,
        signer_name: 'Sofía Paciente',
        relationship_to_patient: 'patient',
        locale: 'es'
      }
    })

    wrapper = await mountSuspended(PublicBudgetTabletSignPage, {
      global: { stubs: { SignatureCanvas: SignatureCanvasStub } }
    })
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledWith(
      'http://localhost:18047/api/v1/budget/public/tablet-sign/current',
      { credentials: 'omit', headers: { Authorization: 'Bearer valid-token-123' } }
    )
    expect(wrapper.find('[data-testid="tablet-sign-payment-plan"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="tablet-sign-submit"]').attributes('disabled')).toBeDefined()

    // Draw signature
    await wrapper.get('[data-testid="draw-stroke"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="tablet-sign-submit"]').attributes('disabled')).toBeUndefined()

    // Transient 500 error -> error banner shown AND signature preserved (#1042)
    fetchMock.mockRejectedValueOnce({ statusCode: 500 })
    await wrapper.get('[data-testid="tablet-sign-submit"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="tablet-sign-submit-error"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="sig-value"]').text()).toBe('data:image/png;base64,FAKEPNG')

    // Retry succeeds -> done screen with zero anchor links
    fetchMock.mockResolvedValueOnce({ data: { signed: true, budget_number: 'PRES-2026-0001' } })
    await wrapper.get('[data-testid="tablet-sign-submit"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="tablet-sign-done"]').exists()).toBe(true)
    expect(wrapper.findAll('a')).toHaveLength(0)
  })

  it('shows link error state with no exit links when token is missing', async () => {
    window.location.hash = ''
    wrapper = await mountSuspended(PublicBudgetTabletSignPage, {
      global: { stubs: { SignatureCanvas: SignatureCanvasStub } }
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="tablet-sign-link-error"]').exists()).toBe(true)
    expect(wrapper.findAll('a')).toHaveLength(0)
  })
})
