import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { usePerformedToast } from '#module-layers/odontogram/frontend/composables/usePerformedToast'

// #1612: "Ir a cobrar" is a plain route into Administration > Payments, shown
// only with payments.record.read (false too when the payments module is off).

const { add, push, granted } = vi.hoisted(() => ({ add: vi.fn(), push: vi.fn(), granted: { value: new Set<string>() } }))
mockNuxtImport('useToast', () => () => ({ add }))
mockNuxtImport('useRouter', () => () => ({ push }))
mockNuxtImport('useI18n', () => () => ({ t: (k: string) => k }))
mockNuxtImport('usePermissions', () => () => ({ can: (p: string) => granted.value.has(p) }))

describe('usePerformedToast', () => {
  beforeEach(() => {
    add.mockReset()
    push.mockReset()
    granted.value = new Set()
  })

  it('has no collect action without payments.record.read', () => {
    usePerformedToast().show({ title: 'Checkup', patientId: 'p1' })
    expect(add.mock.calls[0]![0].actions).toEqual([])
    expect(add.mock.calls[0]![0]).toMatchObject({ color: 'success', description: 'odontogram.performed.recorded' })
  })

  it('adds "Ir a cobrar" routing to the patient payments tab', () => {
    granted.value = new Set(['payments.record.read'])
    usePerformedToast().show({ title: 'Checkup', patientId: 'p1' })
    const [action] = add.mock.calls[0]![0].actions
    expect(action.label).toBe('odontogram.performed.collect')
    action.onClick()
    expect(push).toHaveBeenCalledWith('/patients/p1?tab=administration&adminMode=payments')
  })
})
