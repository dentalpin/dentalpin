import { describe, expect, it } from 'vitest'
import { mountSuspended } from '@nuxt/test-utils/runtime'
import type { Surface, ToothTreatmentView, TreatmentStatus } from '~~/app/types'
import { getTreatmentColor } from '~~/app/config/odontogramConstants'
import ToothDualView from '#module-layers/odontogram/frontend/components/odontogram/ToothDualView.vue'
import { sortOcclusalOverlays } from '#module-layers/odontogram/frontend/components/odontogram/occlusalOverlayOrder'

interface MakeTreatmentOptions {
  id: string
  treatment_type: ToothTreatmentView['treatment_type']
  status?: TreatmentStatus
  surfaces?: Surface[]
  recorded_at?: string
  performed_at?: string | null
  created_at?: string
  tooth_number?: number
}

function makeTreatment(opts: MakeTreatmentOptions): ToothTreatmentView {
  const recordedAt = opts.recorded_at ?? '2026-12-18T10:00:00Z'
  const createdAt = opts.created_at ?? recordedAt
  return {
    id: opts.id,
    treatment_id: opts.id,
    tooth_number: opts.tooth_number ?? 46,
    treatment_type: opts.treatment_type,
    clinical_type: opts.treatment_type,
    surfaces: opts.surfaces ?? ['O'],
    role: null,
    status: opts.status ?? 'existing',
    recorded_at: recordedAt,
    performed_at: opts.performed_at ?? null,
    source_module: 'odontogram',
    created_at: createdAt,
    updated_at: createdAt,
    is_multi: false,
    teeth_count: 1
  }
}

describe('sortOcclusalOverlays', () => {
  it.each([
    'filling_composite',
    'filling_amalgam',
    'filling_temporary',
    'veneer',
    'filling'
  ] as const)('paints existing %s on top of an earlier caries regardless of input order', (restorationType) => {
    const caries = makeTreatment({
      id: 't-caries',
      treatment_type: 'caries',
      recorded_at: '2026-12-18T10:00:00Z'
    })
    const restoration = makeTreatment({
      id: 't-restoration',
      treatment_type: restorationType,
      recorded_at: '2026-12-18T10:05:00Z'
    })

    const forward = sortOcclusalOverlays([caries, restoration]).map(t => t.id)
    const reversed = sortOcclusalOverlays([restoration, caries]).map(t => t.id)

    expect(forward).toEqual(['t-caries', 't-restoration'])
    expect(reversed).toEqual(['t-caries', 't-restoration'])
  })

  it('prefers the restoration when caries and restoration have identical timestamps, even if caries id sorts after', () => {
    const caries = makeTreatment({
      id: 'zzz-caries',
      treatment_type: 'caries',
      recorded_at: '2026-12-18T10:00:00Z',
      created_at: '2026-12-18T10:00:00Z'
    })
    const filling = makeTreatment({
      id: 'aaa-filling',
      treatment_type: 'filling_composite',
      recorded_at: '2026-12-18T10:00:00Z',
      created_at: '2026-12-18T10:00:00Z'
    })

    expect(sortOcclusalOverlays([caries, filling]).map(t => t.id)).toEqual(['zzz-caries', 'aaa-filling'])
    expect(sortOcclusalOverlays([filling, caries]).map(t => t.id)).toEqual(['zzz-caries', 'aaa-filling'])
  })

  it('uses performed_at over recorded_at as the clinical timestamp', () => {
    const caries = makeTreatment({
      id: 't-caries',
      treatment_type: 'caries',
      recorded_at: '2026-12-18T10:00:00Z'
    })
    const performedFilling = makeTreatment({
      id: 't-filling',
      treatment_type: 'filling_composite',
      status: 'existing',
      recorded_at: '2026-12-18T09:00:00Z',
      performed_at: '2026-12-18T11:00:00Z'
    })

    expect(sortOcclusalOverlays([caries, performedFilling]).map(t => t.id)).toEqual(['t-caries', 't-filling'])
    expect(sortOcclusalOverlays([performedFilling, caries]).map(t => t.id)).toEqual(['t-caries', 't-filling'])
  })

  it('paints secondary caries recorded after an existing restoration on top regardless of input order', () => {
    const filling = makeTreatment({
      id: 't-filling',
      treatment_type: 'filling_composite',
      recorded_at: '2026-12-18T09:00:00Z',
      performed_at: '2026-12-18T10:00:00Z'
    })
    const secondaryCaries = makeTreatment({
      id: 't-secondary-caries',
      treatment_type: 'caries',
      recorded_at: '2026-12-18T11:00:00Z'
    })

    expect(sortOcclusalOverlays([filling, secondaryCaries]).map(t => t.id)).toEqual(['t-filling', 't-secondary-caries'])
    expect(sortOcclusalOverlays([secondaryCaries, filling]).map(t => t.id)).toEqual(['t-filling', 't-secondary-caries'])
  })

  it('never lets a planned restoration cover an existing caries, even with a later timestamp', () => {
    const caries = makeTreatment({
      id: 't-caries',
      treatment_type: 'caries',
      status: 'existing',
      recorded_at: '2026-12-18T10:00:00Z'
    })
    const plannedFilling = makeTreatment({
      id: 't-planned-filling',
      treatment_type: 'filling_composite',
      status: 'planned',
      recorded_at: '2026-12-18T12:00:00Z'
    })

    expect(sortOcclusalOverlays([caries, plannedFilling]).map(t => t.id)).toEqual(['t-planned-filling', 't-caries'])
    expect(sortOcclusalOverlays([plannedFilling, caries]).map(t => t.id)).toEqual(['t-planned-filling', 't-caries'])
  })

  it('breaks clinical timestamp ties by created_at and then deterministically by id without mutating input', () => {
    const earlierCreated = makeTreatment({
      id: 'z-first',
      treatment_type: 'filling_amalgam',
      recorded_at: '2026-12-18T10:00:00Z',
      created_at: '2026-12-18T10:00:01Z'
    })
    const laterCreated = makeTreatment({
      id: 'a-second',
      treatment_type: 'filling_composite',
      recorded_at: '2026-12-18T11:00:00+01:00', // same UTC instant as 10:00:00Z
      created_at: '2026-12-18T10:00:02Z'
    })
    const sameTimestampsA = makeTreatment({
      id: 'id-a',
      treatment_type: 'filling_amalgam',
      recorded_at: '2026-12-18T10:00:00Z',
      created_at: '2026-12-18T10:00:05Z'
    })
    const sameTimestampsB = makeTreatment({
      id: 'id-b',
      treatment_type: 'filling_composite',
      recorded_at: '2026-12-18T10:00:00Z',
      created_at: '2026-12-18T10:00:05Z'
    })

    const input = [sameTimestampsB, laterCreated, sameTimestampsA, earlierCreated]
    const snapshot = [...input]

    const resultForward = sortOcclusalOverlays(input).map(t => t.id)
    const resultReverse = sortOcclusalOverlays([...input].reverse()).map(t => t.id)

    expect(input).toEqual(snapshot)
    expect(resultForward).toEqual(['z-first', 'a-second', 'id-a', 'id-b'])
    expect(resultReverse).toEqual(['z-first', 'a-second', 'id-a', 'id-b'])
  })

  it('always paints dot (incipient_caries, pigmentation) and outline (sealant) markers after solid fills', () => {
    const caries = makeTreatment({
      id: 't-caries',
      treatment_type: 'caries',
      recorded_at: '2026-12-18T12:00:00Z'
    })
    const filling = makeTreatment({
      id: 't-filling',
      treatment_type: 'filling_composite',
      recorded_at: '2026-12-18T13:00:00Z'
    })
    const plannedFilling = makeTreatment({
      id: 't-planned',
      treatment_type: 'filling_temporary',
      status: 'planned',
      recorded_at: '2026-12-18T14:00:00Z'
    })
    const incipient = makeTreatment({
      id: 't-incipient',
      treatment_type: 'incipient_caries',
      recorded_at: '2026-12-18T08:00:00Z'
    })
    const pigmentation = makeTreatment({
      id: 't-pigmentation',
      treatment_type: 'pigmentation',
      recorded_at: '2026-12-18T08:30:00Z'
    })
    const sealant = makeTreatment({
      id: 't-sealant',
      treatment_type: 'sealant',
      status: 'planned',
      recorded_at: '2026-12-18T07:00:00Z'
    })

    const orderA = sortOcclusalOverlays([incipient, sealant, filling, pigmentation, caries, plannedFilling])
    const orderB = sortOcclusalOverlays([plannedFilling, caries, pigmentation, filling, sealant, incipient])

    const idsA = orderA.map(t => t.id)
    const idsB = orderB.map(t => t.id)

    expect(idsA).toEqual(idsB)
    // Solid fills come first: planned -> earlier caries -> later filling
    expect(idsA.slice(0, 3)).toEqual(['t-planned', 't-caries', 't-filling'])
    // Outline (sealant) and dots (incipient_caries, pigmentation) come after all solid fills
    expect(idsA.slice(3)).toEqual(['t-sealant', 't-incipient', 't-pigmentation'])
  })
})

describe('ToothDualView occlusal overlay paint order on tooth 46 (#1723)', () => {
  const CARIES_RED = getTreatmentColor('caries')
  const COMPOSITE_BLUE = getTreatmentColor('filling_composite')

  async function mountTooth46(treatments: ToothTreatmentView[]) {
    return mountSuspended(ToothDualView, {
      props: {
        toothNumber: 46,
        generalCondition: 'healthy',
        showLateral: false,
        treatments
      }
    })
  }

  it('paints composite filling blue on top of earlier caries in both input orders', async () => {
    const caries = makeTreatment({
      id: 't-caries',
      treatment_type: 'caries',
      recorded_at: '2026-12-18T10:00:00Z'
    })
    const filling = makeTreatment({
      id: 't-filling',
      treatment_type: 'filling_composite',
      recorded_at: '2026-12-18T10:05:00Z'
    })

    for (const treatments of [[caries, filling], [filling, caries]]) {
      const wrapper = await mountTooth46(treatments)
      const fills = wrapper.findAll('path.treatment-surface-overlay').map(el => el.attributes('fill'))
      expect(fills).toEqual([CARIES_RED, COMPOSITE_BLUE])
      wrapper.unmount()
    }
  })

  it('paints the filling blue when imported caries and filling share a clinical time', async () => {
    const caries = makeTreatment({
      id: 'imported-caries',
      treatment_type: 'caries',
      recorded_at: '2026-12-18T10:00:00Z',
      created_at: '2026-12-20T14:00:01Z'
    })
    const filling = makeTreatment({
      id: 'imported-filling',
      treatment_type: 'filling_composite',
      recorded_at: '2026-12-18T10:00:00Z',
      created_at: '2026-12-20T14:00:00Z'
    })

    for (const treatments of [[caries, filling], [filling, caries]]) {
      const wrapper = await mountTooth46(treatments)
      const fills = wrapper.findAll('path.treatment-surface-overlay').map(el => el.attributes('fill'))
      expect(fills).toEqual([CARIES_RED, COMPOSITE_BLUE])
      wrapper.unmount()
    }
  })

  it('paints secondary caries red on top of earlier composite filling in both input orders', async () => {
    const filling = makeTreatment({
      id: 't-filling',
      treatment_type: 'filling_composite',
      recorded_at: '2026-12-18T10:00:00Z'
    })
    const caries = makeTreatment({
      id: 't-caries',
      treatment_type: 'caries',
      recorded_at: '2026-12-18T11:00:00Z'
    })

    for (const treatments of [[filling, caries], [caries, filling]]) {
      const wrapper = await mountTooth46(treatments)
      const fills = wrapper.findAll('path.treatment-surface-overlay').map(el => el.attributes('fill'))
      expect(fills).toEqual([COMPOSITE_BLUE, CARIES_RED])
      wrapper.unmount()
    }
  })

  it('keeps existing caries red on top of a planned composite filling in both input orders', async () => {
    const caries = makeTreatment({
      id: 't-caries',
      treatment_type: 'caries',
      status: 'existing',
      recorded_at: '2026-12-18T10:00:00Z'
    })
    const plannedFilling = makeTreatment({
      id: 't-planned-filling',
      treatment_type: 'filling_composite',
      status: 'planned',
      recorded_at: '2026-12-18T11:00:00Z'
    })

    for (const treatments of [[caries, plannedFilling], [plannedFilling, caries]]) {
      const wrapper = await mountTooth46(treatments)
      const fills = wrapper.findAll('path.treatment-surface-overlay').map(el => el.attributes('fill'))
      expect(fills).toEqual([COMPOSITE_BLUE, CARIES_RED])
      wrapper.unmount()
    }
  })

  it('paints sealant outline and incipient caries dot after solid caries fill in both input orders', async () => {
    const caries = makeTreatment({
      id: 't-caries',
      treatment_type: 'caries',
      recorded_at: '2026-12-18T12:00:00Z'
    })
    const incipient = makeTreatment({
      id: 't-incipient',
      treatment_type: 'incipient_caries',
      recorded_at: '2026-12-18T09:00:00Z'
    })
    const sealant = makeTreatment({
      id: 't-sealant',
      treatment_type: 'sealant',
      recorded_at: '2026-12-18T08:00:00Z'
    })

    for (const treatments of [[caries, incipient, sealant], [sealant, incipient, caries]]) {
      const wrapper = await mountTooth46(treatments)
      const overlayClasses = wrapper
        .findAll('g.treatment-overlays > path, g.treatment-overlays > circle')
        .map(el => el.attributes('class'))

      expect(overlayClasses).toEqual([
        'treatment-surface-overlay',
        'treatment-outline-overlay',
        'treatment-dot-overlay'
      ])
      wrapper.unmount()
    }
  })
})
