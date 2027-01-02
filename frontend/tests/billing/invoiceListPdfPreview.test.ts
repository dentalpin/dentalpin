import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import InvoicesIndexPage from '../../../backend/app/modules/billing/frontend/pages/invoices/index.vue'

const sampleInvoices = [
  {
    id: 'inv-draft-1',
    invoice_number: null,
    status: 'draft',
    is_historical: false,
    credit_note_for_id: null,
    issue_date: undefined,
    due_date: undefined,
    total: 120,
    total_paid: 0,
    balance_due: 120,
    credited_total: 0,
    is_fully_credited: false,
    created_at: '2026-12-10T10:00:00Z',
    patient: { id: 'p-1', first_name: 'Lucia', last_name: 'Perez' }
  },
  {
    id: 'inv-issued-1',
    invoice_number: 'FAC-2026-0412',
    status: 'issued',
    is_historical: false,
    credit_note_for_id: null,
    issue_date: '2026-12-14',
    due_date: '2027-01-13',
    total: 240,
    total_paid: 0,
    balance_due: 240,
    credited_total: 0,
    is_fully_credited: false,
    created_at: '2026-12-14T10:00:00Z',
    patient: { id: 'p-2', first_name: 'Andres', last_name: 'Gil' }
  }
]

const apiGetMock = vi.fn(async (url: string) => {
  if (url.includes('/api/v1/billing/invoices/view-counts')) {
    return { data: { all: 2, receivable: 1, with_advance: 0, partial: 0, overdue: 0 } }
  }
  return { data: sampleInvoices, total: sampleInvoices.length }
})

const canReadRef = ref(true)

mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('es')
}))
mockNuxtImport('useApi', () => () => ({
  get: apiGetMock,
  post: vi.fn(),
  delete: vi.fn(),
  raw: vi.fn()
}))
mockNuxtImport('usePermissions', () => () => ({
  can: (perm: string) => (perm === 'billing.read' ? canReadRef.value : true)
}))
mockNuxtImport('useClinic', () => () => ({
  currentClinic: ref({ id: 'c-1', country: 'ES', currency: 'EUR' })
}))
vi.stubGlobal('useInvoices', () => ({
  deleteInvoice: vi.fn(),
  fetchOnAccountCandidates: vi.fn(async () => []),
  formatCurrency: (v: number | string) => `${Number(v).toFixed(2)} €`
}))

const PdfPreviewModalStub = defineComponent({
  name: 'PdfPreviewModal',
  props: {
    id: { type: String, required: true },
    kind: { type: String, required: true },
    draft: { type: Boolean, required: true },
    open: { type: Boolean, required: true }
  },
  emits: ['update:open'],
  setup(props) {
    return () => h('div', {
      'data-testid': 'pdf-preview-modal-stub',
      'data-id': props.id,
      'data-kind': props.kind,
      'data-draft': String(props.draft),
      'data-open': String(props.open)
    })
  }
})

describe('Invoice list PDF preview action', () => {
  it('opens PdfPreviewModal with draft=true for drafts and draft=false for issued without navigating', async () => {
    canReadRef.value = true
    const wrapper = await mountSuspended(InvoicesIndexPage, {
      global: {
        stubs: {
          PdfPreviewModal: PdfPreviewModalStub,
          ModuleSlot: true
        }
      }
    })

    const links = wrapper.findAll('a[href^="/invoices/"]')
    expect(links.length).toBe(2)
    const rowClicks: string[] = []
    for (const link of links) {
      link.element.addEventListener('click', (ev: Event) => {
        rowClicks.push(link.attributes('href') ?? '')
        ev.preventDefault()
      })
    }

    const rowPdfButtons = wrapper.findAll('[data-testid="invoice-row-pdf-btn"]')
    expect(rowPdfButtons).toHaveLength(2)

    // Clicking the draft row's PDF button opens modal with draft=true and does NOT bubble/navigate
    await rowPdfButtons[0]!.trigger('click')
    let modal = wrapper.find('[data-testid="pdf-preview-modal-stub"]')
    expect(modal.exists()).toBe(true)
    expect(modal.attributes('data-id')).toBe('inv-draft-1')
    expect(modal.attributes('data-kind')).toBe('invoice')
    expect(modal.attributes('data-draft')).toBe('true')
    expect(modal.attributes('data-open')).toBe('true')
    expect(rowClicks).toHaveLength(0)

    // Clicking the issued row's PDF button opens modal with draft=false and does NOT bubble/navigate
    await rowPdfButtons[1]!.trigger('click')
    modal = wrapper.find('[data-testid="pdf-preview-modal-stub"]')
    expect(modal.attributes('data-id')).toBe('inv-issued-1')
    expect(modal.attributes('data-draft')).toBe('false')
    expect(rowClicks).toHaveLength(0)

    // Clicking outside the icon on the row link still reaches the anchor (navigates)
    await links[1]!.trigger('click')
    expect(rowClicks).toEqual(['/invoices/inv-issued-1'])

    wrapper.unmount()
  })

  it('hides the PDF preview icon when billing.read permission is missing', async () => {
    canReadRef.value = false
    const wrapper = await mountSuspended(InvoicesIndexPage, {
      global: {
        stubs: {
          PdfPreviewModal: PdfPreviewModalStub,
          ModuleSlot: true
        }
      }
    })
    expect(wrapper.findAll('[data-testid="invoice-row-pdf-btn"]')).toHaveLength(0)
    expect(wrapper.findAll('[data-testid="invoice-card-pdf-btn"]')).toHaveLength(0)
    wrapper.unmount()
  })
})
