import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { useTreatments } from '#module-layers/odontogram/frontend/composables/useTreatments'

const { post, patch, toastAdd } = vi.hoisted(() => ({ post: vi.fn(), patch: vi.fn(), toastAdd: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ post, patch }))
mockNuxtImport('useToast', () => () => ({ add: toastAdd }))
mockNuxtImport('useI18n', () => () => ({ t: (k: string) => k }))

const row = (status: string) => ({ id: 't1', status, scope: 'global_mouth', teeth: [] })
const path = '/api/v1/odontogram/patients/p1/treatments'
const requestId = '48000000-0000-4000-8000-000000000001'

describe('useTreatments.createPerformedTreatment', () => {
  beforeEach(() => {
    post.mockReset()
    patch.mockReset()
    toastAdd.mockReset()
  })

  it('records a whole-mouth treatment in one request', async () => {
    post.mockResolvedValue({ data: row('performed') })
    const { createGlobalTreatment, treatments } = useTreatments()
    const result = await createGlobalTreatment('p1', {
      catalogItemId: 'c1',
      scope: 'global_mouth',
      performed: true,
      performedBy: 'synthetic-professional'
    })

    expect(post).toHaveBeenCalledExactlyOnceWith(path, expect.objectContaining({
      scope: 'global_mouth',
      catalog_item_id: 'c1',
      status: 'planned',
      performed_by: 'synthetic-professional',
      performed_request_id: expect.any(String)
    }), expect.anything())
    expect(patch).not.toHaveBeenCalled()
    expect(result?.status).toBe('existing')
    expect(treatments.value).toHaveLength(1)
    expect(toastAdd).not.toHaveBeenCalled()
  })

  it('forwards the performer, a zero price and the same request ID when retrying', async () => {
    post.mockRejectedValueOnce(new Error('synthetic timeout')).mockResolvedValue({ data: row('performed') })
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    const { createPerformedTreatment, treatments } = useTreatments()
    const draft = { scope: 'tooth' as const, tooth_numbers: [16], status: 'planned' as const }
    const options = { performedBy: 'synthetic-professional', price: '0.00', requestId }

    try {
      expect(await createPerformedTreatment('p1', draft, options)).toBeNull()
      expect(treatments.value).toHaveLength(0)
      await createPerformedTreatment('p1', draft, options)
    } finally {
      log.mockRestore()
    }

    expect(post.mock.calls.map(([, body]) => body)).toEqual([
      expect.objectContaining({ price: '0.00', performed_by: options.performedBy, performed_request_id: requestId }),
      expect.objectContaining({ price: '0.00', performed_by: options.performedBy, performed_request_id: requestId })
    ])
  })

  it('keeps charted historical treatment separate from recording performed work', async () => {
    post.mockResolvedValue({ data: row('performed') })
    const { createGlobalTreatment } = useTreatments()
    await createGlobalTreatment('p1', { catalogItemId: 'c1', scope: 'global_mouth', status: 'existing' })
    expect(post.mock.calls[0]?.[1]).toMatchObject({ status: 'performed' })
    expect(post.mock.calls[0]?.[1]).not.toHaveProperty('performed_request_id')
    expect(patch).not.toHaveBeenCalled()
  })
})
