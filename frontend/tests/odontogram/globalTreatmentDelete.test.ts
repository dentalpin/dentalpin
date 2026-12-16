import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, describe, expect, it, vi } from 'vitest'
import OdontogramChart from '#module-layers/odontogram/frontend/components/odontogram/OdontogramChart.vue'
import GlobalTreatmentsStrip from '#module-layers/odontogram/frontend/components/odontogram/GlobalTreatmentsStrip.vue'
import { useOdontogram } from '#module-layers/odontogram/frontend/composables/useOdontogram'
import { useOdontogramData } from '#module-layers/odontogram/frontend/composables/useOdontogramData'
import { useOdontogramTimeline } from '#module-layers/odontogram/frontend/composables/useOdontogramTimeline'
import { useTreatments } from '#module-layers/odontogram/frontend/composables/useTreatments'
import { readFileSync } from 'node:fs'

const en = JSON.parse(readFileSync('i18n/locales/en.json', 'utf8'))

const { get, del } = vi.hoisted(() => ({ get: vi.fn(), del: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, del }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => p === 'odontogram.treatments.write'
}))

vi.stubGlobal('useOdontogram', useOdontogram)
vi.stubGlobal('useOdontogramData', useOdontogramData)
vi.stubGlobal('useOdontogramTimeline', useOdontogramTimeline)
vi.stubGlobal('useTreatments', useTreatments)
vi.stubGlobal('useTreatmentPlans', () => ({}))
vi.stubGlobal('usePerformedToast', () => ({}))
afterAll(() => vi.unstubAllGlobals())

async function openChip(status: string, mode: 'full' | 'planning' = 'full') {
  del.mockReset()
  const treatment = {
    id: 'tr-global', scope: 'global_mouth', status, teeth: [],
    clinical_type: 'migrated', notes: '  Synthetic cleaning  ',
    recorded_at: '2026-05-10T09:00:00Z'
  }
  get.mockImplementation(async (url: string) => {
    if (url.includes('/timeline')) return { data: { dates: [], total: 0 } }
    if (url.includes('/treatments')) return { data: [treatment], total: 1 }
    return { data: { patient_id: 'p1', teeth: [] } }
  })
  const wrapper = await mountSuspended(OdontogramChart, {
    props: { patientId: 'p1', mode },
    global: {
      components: { GlobalTreatmentsStrip },
      stubs: {
        UPopover: {
          props: ['open'],
          emits: ['update:open'],
          template: `<div @click="$emit('update:open', !open)"><slot /><slot v-if="open" name="content" /></div>`
        },
        UModal: { props: ['open'], template: '<section v-if="open" role="dialog"><slot name="content" /></section>' },
        ToothQuadrant: true,
        TreatmentBar: true,
        OdontogramLegend: true,
        TreatmentListSection: true,
        ChangeHistorySection: true,
        SurfaceSelectorPopup: true,
        TreatmentEditModal: true,
        MultiToothConfirmPopup: true,
        TimelineSlider: true,
        SegmentedControl: true
      }
    }
  })
  await flushPromises()
  await wrapper.get('[data-testid="global-chip"]').trigger('click')
  return wrapper
}

describe('OdontogramChart global deletion (#1626)', () => {
  it.each([
    ['planned', en.odontogram.globals.deleteConfirmPlanned],
    ['performed', en.odontogram.globals.deleteConfirmPerformed]
  ])('confirms the %s treatment before deleting it', async (status, message) => {
    const wrapper = await openChip(status)
    await wrapper.get('[data-testid="global-chip-delete"]').trigger('click')
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.get('p').text()).toBe(message.replace('{name}', 'Synthetic cleaning'))
    expect(del).not.toHaveBeenCalled()
    await dialog.findAll('button').find(b => b.text() === en.common.delete)!.trigger('click')
    await flushPromises()
    expect(del).toHaveBeenCalledWith('/api/v1/odontogram/treatments/tr-global', expect.anything())
    wrapper.unmount()
  })

  it('keeps the popover but hides Delete while planning', async () => {
    const wrapper = await openChip('planned', 'planning')
    expect(wrapper.get('[data-testid="global-chip-popover"]').text()).toContain('Synthetic cleaning')
    expect(wrapper.find('[data-testid="global-chip-delete"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
