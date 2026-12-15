import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { useTreatments } from '#module-layers/odontogram/frontend/composables/useTreatments'

// #1612: a treatment created straight as `performed` is charted history and
// books nothing; recording work done today must go through `perform`.

const { post, patch, toastAdd } = vi.hoisted(() => ({ post: vi.fn(), patch: vi.fn(), toastAdd: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ post, patch }))
mockNuxtImport('useToast', () => () => ({ add: toastAdd }))
mockNuxtImport('useI18n', () => () => ({ t: (k: string) => k }))

const row = (status: string) => ({ id: 't1', status, scope: 'global_mouth', teeth: [] })

describe('useTreatments.createPerformedTreatment', () => {
  beforeEach(() => {
    post.mockReset()
    patch.mockReset()
    toastAdd.mockReset()
  })

  it('creates planned (never performed) then performs, for a global_mouth item', async () => {
    post.mockResolvedValue({ data: row('planned') })
    patch.mockResolvedValue({ data: row('performed') })
    const { createGlobalTreatment, treatments } = useTreatments()

    const result = await createGlobalTreatment('p1', {
      catalogItemId: 'c1',
      scope: 'global_mouth',
      performed: true
    })

    expect(post).toHaveBeenCalledWith(
      '/api/v1/odontogram/patients/p1/treatments',
      expect.objectContaining({ scope: 'global_mouth', catalog_item_id: 'c1', status: 'planned' }),
      expect.anything()
    )
    expect(patch).toHaveBeenCalledWith(
      '/api/v1/odontogram/treatments/t1/perform',
      expect.anything(),
      expect.anything()
    )
    expect(result?.status).toBe('existing')
    expect(treatments.value).toHaveLength(1)
    expect(treatments.value[0]!.status).toBe('existing')
    // No generic "performed" toast: the caller shows the walk-in one.
    expect(toastAdd).not.toHaveBeenCalled()
  })

  it('keeps the planned treatment and warns when the perform call fails', async () => {
    post.mockResolvedValue({ data: row('planned') })
    patch.mockRejectedValue(new Error('boom'))
    const { createPerformedTreatment } = useTreatments()
    vi.spyOn(console, 'error').mockImplementation(() => {})

    const result = await createPerformedTreatment('p1', { scope: 'global_mouth', catalog_item_id: 'c1', status: 'existing' })

    expect(result?.status).toBe('planned')
    expect(toastAdd).toHaveBeenCalledTimes(1)
    expect(toastAdd.mock.calls[0]![0]).toMatchObject({ description: 'odontogram.performed.notMarked', color: 'warning' })
  })

  it('returns null without performing when the create fails', async () => {
    post.mockRejectedValue(new Error('boom'))
    const { createPerformedTreatment } = useTreatments()
    vi.spyOn(console, 'error').mockImplementation(() => {})

    expect(await createPerformedTreatment('p1', { scope: 'tooth', tooth_numbers: [16], status: 'planned' })).toBeNull()
    expect(patch).not.toHaveBeenCalled()
  })

  it('a plain create keeps status as sent (no perform)', async () => {
    post.mockResolvedValue({ data: row('planned') })
    const { createGlobalTreatment } = useTreatments()
    await createGlobalTreatment('p1', { catalogItemId: 'c1', scope: 'global_mouth' })
    expect(patch).not.toHaveBeenCalled()
  })

  it('forwards performedBy to PATCH .../perform for a tooth treatment (#1629)', async () => {
    post.mockResolvedValue({ data: { id: 't-tooth', status: 'planned', scope: 'tooth', teeth: [{ tooth_number: 16 }] } })
    patch.mockResolvedValue({ data: { id: 't-tooth', status: 'performed', scope: 'tooth', teeth: [{ tooth_number: 16 }] } })
    const { createPerformedTreatment } = useTreatments()

    await createPerformedTreatment(
      'p1',
      { scope: 'tooth', tooth_numbers: [16], clinical_type: 'filling_composite', status: 'planned' },
      { performedBy: 'prof-synthetic-1' }
    )

    expect(patch).toHaveBeenCalledWith(
      '/api/v1/odontogram/treatments/t-tooth/perform',
      { notes: undefined, performed_by: 'prof-synthetic-1' },
      expect.anything()
    )
  })

  it('forwards performedBy to PATCH .../perform for a global_mouth treatment (#1629)', async () => {
    post.mockResolvedValue({ data: row('planned') })
    patch.mockResolvedValue({ data: row('performed') })
    const { createGlobalTreatment } = useTreatments()

    await createGlobalTreatment('p1', {
      catalogItemId: 'c1',
      scope: 'global_mouth',
      performed: true,
      performedBy: 'prof-synthetic-2'
    })

    expect(patch).toHaveBeenCalledWith(
      '/api/v1/odontogram/treatments/t1/perform',
      { notes: undefined, performed_by: 'prof-synthetic-2' },
      expect.anything()
    )
  })
})
