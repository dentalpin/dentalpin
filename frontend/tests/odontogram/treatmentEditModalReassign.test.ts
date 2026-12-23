import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import TreatmentEditModal from '../../module_layers/odontogram/frontend/components/odontogram/TreatmentEditModal.vue'

// Reassigning the performer of a performed treatment: when the recorded
// performer is not a professional (reception staff who clicked "Realizado"),
// the picker must start empty (never a raw UUID) and saving needs a choice.

const doctor = { id: 'doc-1', first_name: 'Ana', last_name: 'Pérez' }
const professionals = ref([doctor])

mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useProfessionals', () => () => ({
  professionals,
  fetchProfessionals: async () => {},
  getProfessionalFullName: (p: { first_name: string, last_name: string }) => `${p.first_name} ${p.last_name}`
}))

interface ModalVm {
  reassignPerformedBy: string | null
  editingPerformer: boolean
}

function performed(performedBy: string | null) {
  return {
    id: 'v1',
    treatment_id: 't1',
    tooth_number: 16,
    treatment_type: 'filling_composite',
    clinical_type: 'filling_composite',
    surfaces: ['O'],
    role: null,
    status: 'existing',
    recorded_at: '2026-01-01T00:00:00Z',
    notes: '',
    source_module: 'odontogram',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    is_multi: false,
    teeth_count: 1,
    performed_by: performedBy,
    performed_by_name: performedBy ? 'Quien consta' : null
  }
}

async function openPanel(performedBy: string | null) {
  const wrapper = await mountSuspended(TreatmentEditModal, {
    props: { open: true, treatment: performed(performedBy) }
  })
  await flushPromises()
  const vm = wrapper.vm as unknown as ModalVm
  const btn = document.body.querySelector('[data-testid="change-performer-btn"]') as HTMLElement
  btn.click()
  await flushPromises()
  return { wrapper, vm }
}

describe('TreatmentEditModal: change performer', () => {
  it('starts empty and blocks saving when the recorded user is not a professional', async () => {
    const { wrapper, vm } = await openPanel('reception-user-uuid')
    try {
      expect(vm.editingPerformer).toBe(true)
      expect(vm.reassignPerformedBy).toBeNull()
      expect(document.body.textContent).not.toContain('reception-user-uuid')
      const confirm = document.body.querySelector('[data-testid="confirm-reassign-performer-btn"]') as HTMLButtonElement
      expect(confirm.disabled).toBe(true)
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps the recorded professional pre-selected when they are one', async () => {
    const { wrapper, vm } = await openPanel('doc-1')
    try {
      expect(vm.reassignPerformedBy).toBe('doc-1')
    } finally {
      wrapper.unmount()
    }
  })
})
