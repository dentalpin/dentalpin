import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { useUnifiedOdontogram } from '#module-layers/treatment_plan/frontend/composables/useUnifiedOdontogram'

const { get, post, del, patch, can } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  del: vi.fn(),
  patch: vi.fn(),
  can: vi.fn()
}))
mockNuxtImport('useApi', () => () => ({ get, post, del, patch }))
mockNuxtImport('usePermissions', () => () => ({ can }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, values?: { id: string, tooth: number }) =>
    values ? `${key}: ${values.id} / ${values.tooth}` : key
}))

const plans = '/api/v1/treatment_plan/treatment-plans'
const settings = '/api/v1/treatment_plan/settings'
const treatments = '/api/v1/odontogram/patients/p-demo/treatments'
const treatmentUrl = '/api/v1/odontogram/treatments'
const options = { query: { clinic_id: 'clinic-demo' }, errorToast: false }
const denied = { statusCode: 409 }

function treatment(id: string, surfaces: string[] = ['M'], tooth = 16) {
  return {
    id,
    status: 'planned',
    clinical_type: 'filling_composite',
    scope: 'tooth',
    catalog_item_id: 'filling',
    notes: 'Demo',
    teeth: [{ tooth_number: tooth, surfaces }],
    price_snapshot: surfaces.length === 2 ? '85.00' : '60.00'
  }
}

function item(treatmentId: string) {
  return {
    id: `item-${treatmentId}`,
    treatment_id: treatmentId,
    status: 'pending',
    sequence_order: 2,
    assigned_professional_id: 'professional-demo',
    notes: 'Plan demo',
    sessions: [{ status: 'pending' }]
  }
}

function demoApi(existing = false) {
  const calls: string[] = []
  const chart = new Map(existing ? [['old', treatment('old')]] : [])
  const items = new Map(existing ? [['item-old', item('old')]] : [])
  let plan: { id: string, status: string } | null = existing ? { id: 'draft', status: 'draft' } : null
  let nextId = 0
  get.mockImplementation(async (url: string) => {
    if (url === settings) return { data: { unified_odontogram_enabled: true } }
    if (url === treatments) return { data: [...chart.values()], total: chart.size }
    if (url.endsWith('/odontogram')) return { data: { treatments: [...chart.values()] } }
    if (url === plans) return { data: plan ? [plan] : [] }
    if (url === `${plans}/draft` && plan) return { data: { ...plan, items: [...items.values()] } }
    throw new Error(`Unexpected GET ${url}`)
  })
  post.mockImplementation(async (url: string, payload) => {
    calls.push(`post ${url}`)
    if (url === plans) {
      plan = { id: 'draft', status: 'draft' }
      return { data: plan }
    }
    if (url === treatments) {
      const row = {
        ...treatment(`new-${++nextId}`, payload.surfaces, payload.tooth_numbers[0]),
        catalog_item_id: payload.catalog_item_id ?? null,
        status: payload.status
      }
      chart.set(row.id, row)
      return { data: row }
    }
    if (url === `${plans}/draft/items`) {
      const row = item(payload.treatment_id)
      items.set(row.id, row)
      return { data: row }
    }
    throw new Error(`Unexpected POST ${url}`)
  })
  const remove = async (url: string) => {
    calls.push(`delete ${url}`)
    const id = url.split('/').at(-1)!
    if (url.startsWith(treatmentUrl)) chart.delete(id)
    else {
      const row = items.get(id)!
      items.delete(id)
      chart.delete(row.treatment_id)
    }
  }
  del.mockImplementation(remove)
  return { chart, items, calls, remove }
}

async function setup(existing = false) {
  const server = demoApi(existing)
  const model = useUnifiedOdontogram('clinic-demo', 'p-demo')
  expect(await model.load()).toEqual({ ok: true, data: undefined })
  return { ...server, model }
}

describe('useUnifiedOdontogram', () => {
  beforeEach(() => {
    for (const mock of [get, post, del, patch, can]) mock.mockReset()
    can.mockReturnValue(true)
  })

  it('creates one draft for two queued lines and adds each line once', async () => {
    const { model, calls } = await setup()
    expect(post).not.toHaveBeenCalled()

    const [filling, crown] = await Promise.all([
      model.addLine('filling', 16, ['M', 'O', 'M']),
      model.addLine('crown', 26)
    ])
    expect(filling).toMatchObject({ ok: true, data: { price_snapshot: '85.00' } })
    expect(crown.ok).toBe(true)
    expect(calls).toEqual([
      `post ${plans}`,
      `post ${treatments}`, `post ${plans}/draft/items`,
      `post ${treatments}`, `post ${plans}/draft/items`
    ])
    expect(post).toHaveBeenCalledWith(
      treatments, { catalog_item_id: 'filling', tooth_numbers: [16], surfaces: ['M', 'O'], status: 'planned' }, options
    )
    expect(post).toHaveBeenCalledWith(
      treatments, { catalog_item_id: 'crown', tooth_numbers: [26], surfaces: [], status: 'planned' }, options
    )
    expect(model.activePlan.value?.items).toHaveLength(2)
  })

  it('uses the first draft from the server and does not create another plan', async () => {
    const { model } = await setup(true)
    await model.addLine('crown', 26)
    expect(get).toHaveBeenCalledWith(plans, {
      ...options,
      query: { ...options.query, patient_id: 'p-demo', status: 'draft', page_size: 1 }
    })
    expect(post).not.toHaveBeenCalledWith(plans, expect.anything(), expect.anything())
  })

  it('yields its empty new draft to an older draft made by another tab', async () => {
    const { model } = await setup()
    const handleGet = get.getMockImplementation()!
    get.mockImplementation(async (url: string, config) => {
      if (url === plans && config?.query?.page_size === 5) {
        return { data: [
          { id: 'draft', created_at: '2026-01-02T00:00:00Z' },
          { id: 'other', created_at: '2026-01-01T00:00:00Z' }
        ] }
      }
      if (url === `${plans}/other`) return { data: { id: 'other', status: 'draft', items: [] } }
      return handleGet(url, config)
    })
    del.mockResolvedValue(undefined)
    const handlePost = post.getMockImplementation()!
    post.mockImplementation(async (url: string, body, config) => {
      if (url === plans) return { data: { id: 'draft', status: 'draft', created_at: '2026-01-02T00:00:00Z' } }
      if (url === `${plans}/other/items`) return { data: item(body.treatment_id) }
      return handlePost(url, body, config)
    })

    expect((await model.addLine('crown', 26)).ok).toBe(true)
    expect(del).toHaveBeenCalledWith(`${plans}/draft`, options)
    expect(post).toHaveBeenCalledWith(`${plans}/other/items`, expect.anything(), options)
    expect(model.activePlan.value?.id).toBe('other')
  })

  it('records an existing treatment from a catalog pick without creating a plan', async () => {
    const { model } = await setup()
    const result = await model.markExisting({ catalogItemId: 'filling' }, 16, ['O'])
    expect(result.ok).toBe(true)
    expect(post).toHaveBeenCalledWith(
      treatments, { catalog_item_id: 'filling', tooth_numbers: [16], surfaces: ['O'], status: 'performed' }, options
    )
    expect(post).not.toHaveBeenCalledWith(plans, expect.anything(), expect.anything())
  })

  describe('quote', () => {
    function quoteApi(budgetStatus: string | null, withDraft = true) {
      let confirmed = !withDraft
      let sent = false
      get.mockImplementation(async (url: string, config) => {
        if (url === settings) return { data: { unified_odontogram_enabled: true } }
        if (url === treatments) return { data: [treatment('t1')], total: 1 }
        if (url === plans) {
          const wanted = config?.query?.status
          if (wanted === 'draft') return { data: confirmed ? [] : [{ id: 'draft' }] }
          return { data: confirmed || budgetStatus ? [{ id: 'quoted' }, { id: 'older' }] : [] }
        }
        if (url === `${plans}/draft`) return { data: { id: 'draft', status: 'draft', items: [item('t1')] } }
        if (url === `${plans}/quoted`) {
          return { data: {
            id: 'quoted', status: 'pending', items: [], budget_id: 'b1',
            budget: { id: 'b1', status: sent ? 'sent' : (budgetStatus ?? 'draft') }
          } }
        }
        if (url === `${plans}/older`) {
          return { data: { id: 'older', status: 'pending', items: [], budget_id: 'b0', budget: { id: 'b0', status: 'accepted' } } }
        }
        throw new Error(`Unexpected GET ${url}`)
      })
      post.mockImplementation(async (url: string) => {
        if (url === plans) return { data: { id: 'fresh', status: 'draft', created_at: '2026-02-01T00:00:00Z' } }
        if (url === `${plans}/draft/confirm`) confirmed = true
        if (url === '/api/v1/budget/budgets/b1/send') sent = true
        return { data: {} }
      })
    }

    it('confirms the draft plan and then holds the quote', async () => {
      quoteApi(null)
      const model = useUnifiedOdontogram('clinic-demo', 'p-demo')
      await model.load()
      expect(await model.confirmPlan()).toEqual({ ok: true, data: undefined })
      expect(post).toHaveBeenCalledWith(`${plans}/draft/confirm`, undefined, options)
      expect(model.activePlan.value).toBeNull()
      expect(model.quotedPlan.value?.budget?.status).toBe('draft')
    })

    it('keeps every confirmed plan in view and starts a new draft when noting more', async () => {
      quoteApi('sent', false)
      const model = useUnifiedOdontogram('clinic-demo', 'p-demo')
      await model.load()
      expect(model.activePlan.value).toBeNull()
      expect(model.quotedPlans.value.map(row => row.id)).toEqual(['quoted', 'older'])
      const result = await model.addLine('crown', 26)
      expect(result.ok).toBe(true)
      expect(post).toHaveBeenCalledWith(plans, { patient_id: 'p-demo' }, options)
      expect(model.activePlan.value?.id).toBe('fresh')
      expect(model.quotedPlans.value.map(row => row.id)).toEqual(['quoted', 'older'])
    })

    it('marks a line performed while the plan is confirmed and its quote sent or accepted', async () => {
      quoteApi('sent', false)
      patch.mockResolvedValue({ data: { ...treatment('t1'), status: 'performed' } })
      const model = useUnifiedOdontogram('clinic-demo', 'p-demo')
      await model.load()
      const pendingBefore = get.mock.calls.filter(([url, config]) => url === plans && config.query.status.includes('pending')).length
      expect((await model.markPerformed('t1', 'professional-demo')).ok).toBe(true)
      expect(patch).toHaveBeenCalledWith(`${treatmentUrl}/t1/perform`, { performed_by: 'professional-demo' }, options)
      const pendingAfter = get.mock.calls.filter(([url, config]) => url === plans && config.query.status.includes('pending')).length
      expect(pendingAfter).toBe(pendingBefore + 1)
      expect(model.quotedPlans.value).toHaveLength(2)
    })

    it('does not mark performed without a professional', async () => {
      quoteApi('sent', false)
      const model = useUnifiedOdontogram('clinic-demo', 'p-demo')
      await model.load()
      expect(await model.markPerformed('t1', '')).toMatchObject({ ok: false, error: { code: 'invalidLine' } })
      expect(patch).not.toHaveBeenCalled()
    })

    it('refuses to confirm without the confirm permission and sends nothing', async () => {
      quoteApi(null)
      can.mockImplementation((code: string) => code !== 'treatment_plan.plans.confirm')
      const model = useUnifiedOdontogram('clinic-demo', 'p-demo')
      await model.load()
      expect(await model.confirmPlan()).toMatchObject({ ok: false, error: { code: 'readonly' } })
      expect(post).not.toHaveBeenCalled()
    })

    it('presents a draft quote by hand and refuses one that is already sent', async () => {
      quoteApi('draft')
      const model = useUnifiedOdontogram('clinic-demo', 'p-demo')
      await model.load()
      expect((await model.presentBudget()).ok).toBe(true)
      expect(post).toHaveBeenCalledWith(
        '/api/v1/budget/budgets/b1/send', { send_email: false, send_method: 'manual' }, options
      )
      expect(model.quotedPlan.value?.budget?.status).toBe('sent')
      post.mockClear()
      expect(await model.presentBudget()).toMatchObject({ ok: false, error: { code: 'invalidLine' } })
      expect(post).not.toHaveBeenCalled()
    })

    it('does not present without the budget write permission', async () => {
      quoteApi('draft')
      can.mockImplementation((code: string) => code !== 'budget.write')
      const model = useUnifiedOdontogram('clinic-demo', 'p-demo')
      await model.load()
      expect(await model.presentBudget()).toMatchObject({ ok: false, error: { code: 'readonly' } })
      expect(post).not.toHaveBeenCalled()
    })
  })

  it('deletes a newly created treatment when linking it fails', async () => {
    const { model, chart } = await setup(true)
    const handlePost = post.getMockImplementation()!
    post.mockImplementation((url, body, config) =>
      url.endsWith('/items') ? Promise.reject(denied) : handlePost(url, body, config)
    )

    expect(await model.addLine('crown', 26)).toMatchObject({ ok: false, error: { code: 'addItem' } })
    expect(del).toHaveBeenCalledWith(`${treatmentUrl}/new-1`, options)
    expect([...chart.keys()]).toEqual(['old'])
    expect(model.treatments.value.map(row => row.id)).toEqual(['old'])
  })

  it('returns the exact treatment and tooth when rollback fails', async () => {
    const { model } = await setup(true)
    const handlePost = post.getMockImplementation()!
    post.mockImplementation((url, body, config) =>
      url.endsWith('/items') ? Promise.reject(denied) : handlePost(url, body, config)
    )
    del.mockRejectedValueOnce(denied)
    expect(await model.addLine('crown', 26)).toMatchObject({
      ok: false,
      error: {
        code: 'rollback',
        message: 'treatmentPlans.unifiedOdontogram.rollbackFailed: new-1 / 26',
        recovery: { treatment: { id: 'new-1' } }
      }
    })
    expect(model.treatments.value.map(row => row.id)).toEqual(['old', 'new-1'])
  })

  it('replaces faces, retaining notes and letting the backend price and snapshot sessions', async () => {
    const { model, calls } = await setup(true)
    expect(await model.changeSurfaces('old', ['M', 'O'])).toMatchObject({
      ok: true, data: { id: 'new-1', price_snapshot: '85.00' }
    })
    expect(calls).toEqual([
      `post ${treatments}`, `post ${plans}/draft/items`, `delete ${plans}/draft/items/item-old`
    ])
    expect(post).toHaveBeenCalledWith(
      treatments, {
        catalog_item_id: 'filling', tooth_numbers: [16], surfaces: ['M', 'O'], notes: 'Demo', status: 'planned'
      }, options
    )
    expect(post).toHaveBeenCalledWith(
      `${plans}/draft/items`, {
        treatment_id: 'new-1', sequence_order: 2, assigned_professional_id: 'professional-demo', notes: 'Plan demo'
      }, options
    )
    expect(model.treatments.value.map(row => row.id)).toEqual(['new-1'])
  })

  it('keeps the previous line when linking the replacement fails', async () => {
    const { model, items, chart } = await setup(true)
    const handlePost = post.getMockImplementation()!
    post.mockImplementation((url, body, config) =>
      url.endsWith('/items') ? Promise.reject(denied) : handlePost(url, body, config)
    )
    expect(await model.changeSurfaces('old', ['M', 'O'])).toMatchObject({
      ok: false, error: { code: 'addItem' }
    })
    expect([...items.keys()]).toEqual(['item-old'])
    expect([...chart.keys()]).toEqual(['old'])
  })

  it('removes the linked replacement when removing the previous line is refused', async () => {
    const { model, items, chart, remove } = await setup(true)
    del.mockImplementation((url: string) =>
      url.endsWith('/item-old') ? Promise.reject(denied) : remove(url)
    )
    expect(await model.changeSurfaces('old', ['M', 'O'])).toMatchObject({
      ok: false, error: { code: 'removeItem' }
    })
    expect(del).toHaveBeenNthCalledWith(2, `${plans}/draft/items/item-new-1`, options)
    expect([...items.keys()]).toEqual(['item-old'])
    expect([...chart.keys()]).toEqual(['old'])
  })

  it('identifies the linked replacement when both removals are refused', async () => {
    const { model, chart, items } = await setup(true)
    del.mockRejectedValue(denied)
    expect(await model.changeSurfaces('old', ['M', 'O'])).toMatchObject({
      ok: false,
      error: {
        code: 'rollback',
        recovery: { treatment: { id: 'new-1' }, planId: 'draft', itemId: 'item-new-1' }
      }
    })
    expect([...items.keys()]).toEqual(['item-old', 'item-new-1'])
    expect([...chart.keys()]).toEqual(['old', 'new-1'])
  })

  it('does not remove the replacement if the previous removal cannot be verified', async () => {
    const { model, remove } = await setup(true)
    del.mockImplementationOnce(async (url: string) => {
      await remove(url)
      get.mockRejectedValueOnce(new Error('offline'))
      throw new Error('lost response')
    })
    expect(await model.changeSurfaces('old', ['M', 'O'])).toMatchObject({
      ok: false, error: { code: 'unverified', recovery: { itemId: 'item-new-1' } }
    })
    expect(del).toHaveBeenCalledTimes(1)
  })

  it('keeps the replacement when the response to removing the previous line was lost', async () => {
    const { model, items, chart, remove } = await setup(true)
    del.mockImplementationOnce(async (url: string) => {
      await remove(url)
      throw new Error('lost response')
    })
    expect(await model.changeSurfaces('old', ['M', 'O'])).toMatchObject({ ok: true })
    expect([...items.keys()]).toEqual(['item-new-1'])
    expect([...chart.keys()]).toEqual(['new-1'])
  })

  it('records an existing condition without catalog and without creating a plan', async () => {
    const { model, calls } = await setup()
    expect(await model.markExisting('crown', 46)).toMatchObject({
      ok: true, data: { status: 'existing', catalog_item_id: null }
    })
    expect(calls).toEqual([`post ${treatments}`])
    expect(post).toHaveBeenCalledWith(treatments, {
      clinical_type: 'crown', tooth_numbers: [46], surfaces: [], status: 'performed'
    }, options)
    expect(model.activePlan.value).toBeNull()
  })

  it('removes a draft item through the plan so sessions and chart are cleaned up', async () => {
    const { model, chart, items } = await setup(true)
    expect(await model.removeLine('old')).toMatchObject({ ok: true })
    expect(del).toHaveBeenCalledExactlyOnceWith(`${plans}/draft/items/item-old`, options)
    expect(chart.size).toBe(0)
    expect(items.size).toBe(0)
    expect(model.activePlan.value?.items).toHaveLength(0)
    expect(model.treatments.value).toHaveLength(0)
  })

  it('uses the existing perform action and requires a selected professional', async () => {
    const { model } = await setup(true)
    expect(await model.markPerformed('old', '')).toMatchObject({ ok: false })
    expect(patch).not.toHaveBeenCalled()
    patch.mockResolvedValueOnce({ data: {
      ...treatment('old'), status: 'performed', performed_by: 'professional-demo'
    } })
    expect(await model.markPerformed('old', 'professional-demo')).toMatchObject({ ok: true })
    expect(patch).toHaveBeenCalledWith(
      `${treatmentUrl}/old/perform`, { performed_by: 'professional-demo' }, options
    )
  })

  it('forwards an overridden price (including zero) when marking performed', async () => {
    const { model } = await setup(true)
    patch.mockResolvedValueOnce({ data: {
      ...treatment('old'), status: 'performed', performed_by: 'professional-demo', price_snapshot: '0.00'
    } })
    expect(await model.markPerformed('old', 'professional-demo', { price: '0.00' })).toMatchObject({
      ok: true, data: { price_snapshot: '0.00' }
    })
    expect(patch).toHaveBeenCalledWith(
      `${treatmentUrl}/old/perform`,
      { performed_by: 'professional-demo', price: '0.00' },
      options
    )
  })

  it('loads the chart for read-only staff and blocks mutations', async () => {
    can.mockImplementation((permission: string) => !permission.startsWith('odontogram.treatments.'))
    const { model } = await setup(true)
    expect(model.treatments.value).toHaveLength(1)
    expect(get).toHaveBeenCalledWith(
      '/api/v1/odontogram/patients/p-demo/odontogram', options
    )
    expect(await model.addLine('crown', 26)).toMatchObject({ ok: false, error: { code: 'readonly' } })
    expect(post).not.toHaveBeenCalled()
  })

  it('does not load or mutate clinical data when the option is off', async () => {
    get.mockResolvedValueOnce({ data: { unified_odontogram_enabled: false } })
    const model = useUnifiedOdontogram('clinic-demo', 'p-demo')
    expect(await model.load()).toMatchObject({ ok: true })
    expect(await model.addLine('crown', 26)).toMatchObject({ ok: false })
    expect(get).toHaveBeenCalledExactlyOnceWith(settings, options)
    expect(post).not.toHaveBeenCalled()
  })
})
