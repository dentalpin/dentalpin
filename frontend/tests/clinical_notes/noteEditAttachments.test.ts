import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import AppointmentNotesPanel from '../../module_layers/clinical_notes/frontend/components/AppointmentNotesPanel.vue'
import DiagnosisNotesSidebar from '../../module_layers/clinical_notes/frontend/components/DiagnosisNotesSidebar.vue'
import PlanNotesTimeline from '../../module_layers/clinical_notes/frontend/components/PlanNotesTimeline.vue'
import RecentNotesFeed from '../../module_layers/clinical_notes/frontend/components/RecentNotesFeed.vue'
import TreatmentNoteButton from '../../module_layers/clinical_notes/frontend/components/TreatmentNoteButton.vue'
import { useNoteEditRights } from '../../module_layers/clinical_notes/frontend/composables/useNoteEditRights'

// #1678: NoteComposer offers "Attach photo or document" while editing too.
// Every host's edit branch sent only the body, so the uploaded file stayed
// unlinked in the patient's documents while the UI said "saved".

const ME = 'user-me'

mockNuxtImport('usePermissions', () => () => ({
  can: () => true,
  canAny: () => true,
  isAdmin: { value: false }
}))
mockNuxtImport('useAuth', () => () => ({ user: ref({ id: ME }) }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))

const author = { id: ME, full_name: 'Me', email: null }
const savedNote = {
  id: 'n1',
  clinic_id: 'c1',
  note_type: 'diagnosis',
  owner_type: 'patient',
  owner_id: 'p1',
  tooth_number: null,
  body: 'edited',
  author_id: ME,
  author,
  created_at: '2026-01-01T10:00:00Z',
  updated_at: '2026-01-01T10:00:00Z',
  attachments: []
}
const recentEntry = {
  id: 'n1',
  note_type: 'diagnosis',
  owner_type: 'patient',
  owner_id: 'p1',
  tooth_number: null,
  body: 'body',
  created_at: '2026-01-01T10:00:00Z',
  updated_at: '2026-01-01T10:00:00Z',
  author,
  linked: { kind: 'patient', id: 'p1', label: null, tooth_number: null },
  attachments: []
}
const planEntry = {
  source: 'plan',
  note_id: 'n1',
  owner_id: 'plan1',
  plan_item_id: null,
  body: 'body',
  author_id: ME,
  author,
  created_at: '2026-01-01T10:00:00Z',
  updated_at: null,
  attachments: []
}

// What the edit sent as attachment ids, recorded at whichever layer runs:
// the real useClinicalNotes (module layers registered) reaches api.patch,
// the stubbed one (CI's frontend-test has no layers) records its argument.
const sent = vi.hoisted(() => ({ ids: [] as unknown[] }))
mockNuxtImport('useApi', () => () => ({
  get: vi.fn(async () => ({ data: [] })),
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(async (_url: string, payload: { attachment_document_ids?: string[] }) => {
    sent.ids.push(payload.attachment_document_ids)
    return { data: savedNote }
  }),
  del: vi.fn(),
  raw: vi.fn()
}))
vi.stubGlobal('useClinicalNotes', () => ({
  listRecentForPatient: vi.fn(async () => []),
  listForOwner: vi.fn(async () => []),
  listMergedForPlan: vi.fn(async () => []),
  createNote: vi.fn(),
  updateNote: vi.fn(async (_id: string, _body: string, ids?: string[]) => {
    sent.ids.push(ids)
    return savedNote
  }),
  deleteNote: vi.fn()
}))
vi.stubGlobal('useNoteTypeMeta', () => ({
  metaFor: () => ({ color: 'neutral', icon: 'i-lucide-x', labelKey: 'k', templateCategory: 'c' }),
  allTypes: () => ['administrative', 'diagnosis', 'treatment', 'treatment_plan', 'appointment_clinical', 'appointment_administrative']
}))
vi.stubGlobal('useNoteEditRights', useNoteEditRights)
afterAll(() => vi.unstubAllGlobals())
afterEach(() => {
  sent.ids = []
})

const NoteComposer = defineComponent({
  name: 'NoteComposer',
  props: ['noteType', 'initialBody', 'toothNumber', 'hideToothBinding', 'patientId', 'busy', 'templateCategory', 'autofocus'],
  emits: ['submit', 'cancel'],
  setup: (_, { expose }) => {
    expose({ reset: () => {} })
    return () => h('div', { 'data-stub': 'NoteComposer' })
  }
})
const UPopover = defineComponent({
  name: 'UPopover',
  setup: (_, { slots }) => () => h('div', [slots.default?.(), slots.content?.()])
})
const stubs = { NoteComposer, UPopover, NoteCard: true, UAvatar: true }

type Setup = { startEdit: (e: unknown) => void, handleOpen?: (v: boolean) => void }

async function mountEditing(component: object, props: Record<string, unknown>, entry: unknown, open = false) {
  const wrapper = await mountSuspended(component, { props, global: { stubs } })
  const setup = (wrapper.vm as unknown as { $: { setupState: Setup } }).$.setupState
  if (open) setup.handleOpen!(true)
  await flushPromises()
  setup.startEdit(entry)
  await flushPromises()
  return wrapper
}

const SURFACES: Array<[string, object, Record<string, unknown>, unknown, boolean?]> = [
  ['RecentNotesFeed', RecentNotesFeed, { ctx: { patient: { id: 'p1' } } }, recentEntry],
  ['DiagnosisNotesSidebar', DiagnosisNotesSidebar, { ctx: { patientId: 'p1', selectedTooth: 36 } }, recentEntry],
  ['AppointmentNotesPanel', AppointmentNotesPanel, { ctx: { appointmentId: 'a1', patientId: 'p1' } }, { ...savedNote, note_type: 'appointment_clinical', owner_type: 'appointment' }],
  ['TreatmentNoteButton', TreatmentNoteButton, { ctx: { treatmentId: 't1', patientId: 'p1' } }, recentEntry, true],
  ['PlanNotesTimeline', PlanNotesTimeline, { planId: 'plan1', items: [], patientId: 'p1' }, planEntry]
]

describe('editing a clinical note keeps the files attached in the composer (#1678)', () => {
  it.each(SURFACES)('%s: the edit sends the attached document ids', async (_, component, props, entry, open) => {
    const wrapper = await mountEditing(component, props, entry, open)
    wrapper.findComponent(NoteComposer).vm.$emit('submit', {
      body: 'edited',
      toothNumber: null,
      attachmentDocumentIds: ['doc-added-on-edit']
    })
    await flushPromises()
    expect(sent.ids).toEqual([['doc-added-on-edit']])
  })

  it('DiagnosisNotesSidebar: hides "bind to tooth" while editing, since the edit keeps the tooth', async () => {
    const wrapper = await mountSuspended(DiagnosisNotesSidebar, {
      props: { ctx: { patientId: 'p1', selectedTooth: 36 } },
      global: { stubs }
    })
    await flushPromises()
    expect(wrapper.findComponent(NoteComposer).props('hideToothBinding')).toBe(false)
    ;(wrapper.vm as unknown as { $: { setupState: Setup } }).$.setupState.startEdit(recentEntry)
    await flushPromises()
    expect(wrapper.findComponent(NoteComposer).props('hideToothBinding')).toBe(true)
  })
})
