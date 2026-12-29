import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import SetRecallButton from '../../module_layers/recalls/frontend/components/SetRecallButton.vue'
import RecallSummaryFeed from '../../module_layers/recalls/frontend/components/RecallSummaryFeed.vue'
import { usePatientRecalls } from '../../module_layers/recalls/frontend/composables/useRecalls'

// #1557: the patient's recall list lives in app-wide useState. The hero card
// (SetRecallButton) and the summary feed only fetched it the first time, so a
// recall set from a treatment row, or closed on /recalls, did not show when
// the user came back to the Summary tab (which unmounts while hidden).

const { get, server } = vi.hoisted(() => ({
  get: vi.fn(),
  server: { recalls: [] as unknown[] }
}))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))
// CI's frontend-test does not register module layers, so the layer
// composable is not auto-imported there: provide the real one.
vi.stubGlobal('usePatientRecalls', usePatientRecalls)

const PID = '22222222-2222-4222-8222-222222222222'
const ctx = { patient: { id: PID, do_not_contact: false, status: 'active' } }
const recall = {
  id: 'r1', clinic_id: 'c', patient_id: PID, due_month: '2027-06-01', reason: 'hygiene',
  priority: 'normal', status: 'pending', contact_attempt_count: 0,
  created_at: '2026-12-12T08:00:00Z', updated_at: '2026-12-12T08:00:00Z'
}
const stubs = { SetRecallModal: true }

describe('patient summary recall surfaces', () => {
  it('show a recall created while the summary was not mounted', async () => {
    get.mockImplementation(() => Promise.resolve({ data: server.recalls }))
    server.recalls = []

    const firstCard = await mountSuspended(SetRecallButton, { props: { ctx }, global: { stubs } })
    const firstFeed = await mountSuspended(RecallSummaryFeed, { props: { ctx } })
    await flushPromises()
    expect(firstCard.text()).not.toContain('recalls.activeRecallHint')
    firstCard.unmount() // user switches to the Odontogram / Plan tab
    firstFeed.unmount()

    server.recalls = [recall] // recall set from a treatment row
    get.mockClear()
    const card = await mountSuspended(SetRecallButton, { props: { ctx }, global: { stubs } })
    const feed = await mountSuspended(RecallSummaryFeed, { props: { ctx } })
    await flushPromises()

    expect(card.text()).toContain('recalls.activeRecallHint')
    expect(card.text()).toContain('recalls.reasons.hygiene')
    expect(feed.text()).toContain('recalls.reasons.hygiene')
    expect(get).toHaveBeenCalledWith(`/api/v1/recalls/patients/${PID}`)
    for (const surface of [card, feed]) {
      const history = surface.findAllComponents({ name: 'NuxtLink' }).find(b => String(b.props('to')).includes('/recalls?'))
      expect(history?.props('to')).toBe(`/recalls?patient_id=${PID}&month=&status=__any__&closed=1`)
    }
    card.unmount()
    feed.unmount()
  })

  it('card and feed mounting together share one request', async () => {
    let resolve!: (v: unknown) => void
    get.mockReset()
    get.mockImplementation(() => new Promise((r) => {
      resolve = r
    }))
    const card = await mountSuspended(SetRecallButton, { props: { ctx }, global: { stubs } })
    const feed = await mountSuspended(RecallSummaryFeed, { props: { ctx } })
    expect(get).toHaveBeenCalledTimes(1)
    resolve({ data: [recall] })
    await flushPromises()
    expect(card.text()).toContain('recalls.activeRecallHint')
    expect(feed.text()).toContain('recalls.reasons.hygiene')
  })
})
