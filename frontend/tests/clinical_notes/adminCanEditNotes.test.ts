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

// #1403: PATCH/DELETE /clinical_notes/notes/{id} accept the author OR an
// admin. Every note surface used to offer edit/delete to the author only,
// so an admin could not fix a note left by someone else.

const ME = 'user-me'
const OTHER = 'user-other'

const state = vi.hoisted(() => ({ granted: new Set<string>(), admin: false }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => state.granted.has(p),
  canAny: (ps: string[]) => ps.some(p => state.granted.has(p)),
  isAdmin: { get value() { return state.admin } }
}))
mockNuxtImport('useAuth', () => () => ({ user: ref({ id: ME }) }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))

const author = (id: string) => ({ id, full_name: 'Someone', email: null })
const recentEntry = (authorId: string) => ({
  id: `n-${authorId}`,
  note_type: 'diagnosis',
  owner_type: 'patient',
  owner_id: 'p1',
  tooth_number: null,
  body: 'body',
  created_at: '2026-01-01T10:00:00Z',
  updated_at: '2026-01-01T10:00:00Z',
  author: author(authorId),
  linked: { kind: 'patient', id: 'p1', label: null, tooth_number: null },
  attachments: []
})
const ownerNote = (authorId: string, noteType: string, ownerType: string) => ({
  id: `n-${authorId}`,
  clinic_id: 'c1',
  note_type: noteType,
  owner_type: ownerType,
  owner_id: 'o1',
  tooth_number: null,
  body: 'body',
  author_id: authorId,
  author: author(authorId),
  created_at: '2026-01-01T10:00:00Z',
  updated_at: '2026-01-01T10:00:00Z',
  attachments: []
})
const planEntry = (authorId: string) => ({
  source: 'plan',
  note_id: `n-${authorId}`,
  owner_id: 'plan1',
  plan_item_id: null,
  body: 'body',
  author_id: authorId,
  author: author(authorId),
  created_at: '2026-01-01T10:00:00Z',
  updated_at: null,
  attachments: []
})

const notes = vi.hoisted(() => ({ authorId: '' }))
// One fake backend for both setups: with module layers the real
// useClinicalNotes runs on top of the mocked useApi; without them (CI's
// frontend-test registers no layers, so layer composables are not
// auto-imported) the stubbed global below reads the same fake.
function fakeGet(url: string): unknown[] {
  if (url.includes('/recent')) return [recentEntry(notes.authorId)]
  if (url.includes('/merged')) return [planEntry(notes.authorId)]
  if (url.includes('owner_type=treatment')) return [ownerNote(notes.authorId, 'treatment', 'treatment')]
  if (url.includes('owner_type=appointment')) return [ownerNote(notes.authorId, 'appointment_clinical', 'appointment')]
  return []
}
mockNuxtImport('useApi', () => () => ({
  get: vi.fn(async (url: string) => ({ data: fakeGet(url) })),
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  raw: vi.fn()
}))
vi.stubGlobal('useClinicalNotes', () => ({
  listRecentForPatient: vi.fn(async () => fakeGet('/recent')),
  listForOwner: vi.fn(async (ownerType: string) => fakeGet(`owner_type=${ownerType}`)),
  listMergedForPlan: vi.fn(async () => fakeGet('/merged')),
  createNote: vi.fn(),
  updateNote: vi.fn(),
  deleteNote: vi.fn()
}))
vi.stubGlobal('useNoteTypeMeta', () => ({
  metaFor: () => ({ color: 'neutral', icon: 'i-lucide-x', labelKey: 'k', templateCategory: 'c' }),
  allTypes: () => ['administrative', 'diagnosis', 'treatment', 'treatment_plan', 'appointment_clinical', 'appointment_administrative']
}))
// The edit rule itself is always the real composable.
vi.stubGlobal('useNoteEditRights', useNoteEditRights)
afterAll(() => vi.unstubAllGlobals())
afterEach(() => {
  state.granted = new Set()
  state.admin = false
})

const NoteCard = defineComponent({
  name: 'NoteCard',
  props: ['noteId', 'noteType', 'body', 'createdAt', 'author', 'linked', 'attachments', 'canEdit'],
  setup: props => () => h('div', { 'data-stub': 'NoteCard', 'data-can-edit': String(!!props.canEdit) })
})
// Render both the trigger and the popover content so the note list shows.
const UPopover = defineComponent({
  name: 'UPopover',
  setup: (_, { slots }) => () => h('div', [slots.default?.(), slots.content?.()])
})
const stubs = { NoteCard, UPopover, NoteComposer: true, UAvatar: true }

async function editableInCards(component: object, props: Record<string, unknown>, open = false) {
  const wrapper = await mountSuspended(component, { props, global: { stubs } })
  if (open) {
    // TreatmentNoteButton loads the full list when the popover opens.
    ;(wrapper.vm as unknown as { $: { setupState: { handleOpen: (v: boolean) => void } } })
      .$.setupState.handleOpen(true)
  }
  await flushPromises()
  const cards = wrapper.findAll('[data-stub="NoteCard"]')
  expect(cards.length).toBe(1)
  return cards[0]!.attributes('data-can-edit') === 'true'
}

const SURFACES: Array<[string, () => Promise<boolean>]> = [
  ['RecentNotesFeed', () => editableInCards(RecentNotesFeed, { ctx: { patient: { id: 'p1' } } })],
  ['DiagnosisNotesSidebar', () => editableInCards(DiagnosisNotesSidebar, { ctx: { patientId: 'p1' } })],
  ['AppointmentNotesPanel', () => editableInCards(AppointmentNotesPanel, { ctx: { appointmentId: 'a1' } })],
  ['TreatmentNoteButton', () => editableInCards(TreatmentNoteButton, { ctx: { treatmentId: 't1' } }, true)],
  ['PlanNotesTimeline', async () => {
    const wrapper = await mountSuspended(PlanNotesTimeline, {
      props: { planId: 'plan1', items: [] },
      global: { stubs }
    })
    await flushPromises()
    return wrapper.find('[aria-label="common.edit"]').exists()
  }]
]

const NOTES_RW = ['clinical_notes.notes.read', 'clinical_notes.notes.write']

describe('clinical note edit/delete follows the backend author-or-admin rule (#1403)', () => {
  it.each(SURFACES)('%s: an admin can edit a note written by someone else', async (_, editable) => {
    state.granted = new Set([...NOTES_RW, 'admin.users.write'])
    state.admin = true
    notes.authorId = OTHER
    expect(await editable()).toBe(true)
  })

  it.each(SURFACES)('%s: a non-admin cannot edit someone else\'s note', async (_, editable) => {
    state.granted = new Set(NOTES_RW)
    notes.authorId = OTHER
    expect(await editable()).toBe(false)
  })

  it.each(SURFACES)('%s: the author can edit their own note', async (_, editable) => {
    state.granted = new Set(NOTES_RW)
    notes.authorId = ME
    expect(await editable()).toBe(true)
  })

  it.each(SURFACES)('%s: without notes.write nobody can edit, admin flag or not', async (_, editable) => {
    state.granted = new Set(['clinical_notes.notes.read'])
    state.admin = true
    notes.authorId = ME
    expect(await editable()).toBe(false)
  })
})
