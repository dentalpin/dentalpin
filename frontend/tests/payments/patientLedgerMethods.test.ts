import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import es from '../../module_layers/payments/frontend/i18n/locales/es.json'
import PatientPaymentsPanel from '../../module_layers/payments/frontend/components/PatientPaymentsPanel.vue'

mockNuxtImport('useI18n', () => () => ({
  locale: ref('es'),
  t: (key: string) => {
    const method = key.replace('payments.methods.', '') as keyof typeof es.payments.methods
    return es.payments.methods[method] ?? key
  }
}))
mockNuxtImport('usePermissions', () => () => ({ can: () => false }))

afterEach(() => vi.unstubAllGlobals())

it('translates payment methods only and keeps unknown descriptions readable', async () => {
  const timeline = [
    ['payment', 'card'],
    ['payment', 'cash'],
    ['payment', 'bank_transfer'],
    ['payment', 'transfer'],
    ['payment', 'legacy'],
    ['refund', 'card'],
    ['earned', 'cash']
  ].map(([entry_type, description], i) => ({
    entry_type, description, amount: '10.00', occurred_at: '2026-01-01', reference_id: String(i)
  }))
  vi.stubGlobal('usePaymentRecorded', () => ({ workMarkedTick: ref(0) }))
  vi.stubGlobal('usePayments', () => ({
    fetchPatientLedger: async () => ({ timeline }),
    fetchPendingCharges: async () => []
  }))
  const panel = await mountSuspended(PatientPaymentsPanel, {
    props: { ctx: { patient: null, patientId: 'patient-1' } },
    global: { stubs: { ModuleSlot: true, PaymentCreateModal: true, PaymentReallocateModal: true, RefundConfirmModal: true } }
  })
  await flushPromises()
  const labels = panel.findAll('li .truncate').map(node => node.text())
  expect(labels).toEqual(['Tarjeta', 'Efectivo', 'Transferencia', 'Transferencia', 'legacy', 'card', 'cash'])
  panel.unmount()
})
