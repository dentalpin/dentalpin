import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import TreatmentNoteButton from '../../../backend/app/modules/clinical_notes/frontend/components/TreatmentNoteButton.vue'

// GET /clinical_notes/notes?owner_type=treatment returns ``author`` with
// full_name/email. The treatment note popover used to rebuild the author
// as ``{ id, full_name: null, email: null }``, so NoteCard showed
// "Unknown author" for every note (#1402).

const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true, isAdmin: { value: false } }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useAuth', () => () => ({ user: { value: { id: 'u-1' } } }))

const authors: unknown[] = []
const NoteCardStub = defineComponent({
  name: 'NoteCard',
  props: ['noteId', 'noteType', 'body', 'createdAt', 'author', 'linked', 'attachments', 'canEdit'],
  setup(props) {
    authors.push(props.author)
    return () => h('div', { class: 'note-card-stub' })
  }
})
const PopoverStub = { template: '<div><slot /><slot name="content" /></div>' }

function note(overrides: Record<string, unknown> = {}) {
  return {
    id: 'n-1',
    clinic_id: 'c-1',
    note_type: 'treatment',
    owner_type: 'treatment',
    owner_id: 't-1',
    tooth_number: null,
    body: 'Body',
    author_id: 'u-2',
    author: { id: 'u-2', full_name: 'Ana Garcia', email: 'ana@example.com' },
    created_at: '2026-01-01T10:00:00Z',
    updated_at: '2026-01-01T10:00:00Z',
    attachments: [],
    ...overrides
  }
}

async function mountButton() {
  const w = await mountSuspended(TreatmentNoteButton, {
    props: { ctx: { treatmentId: 't-1' } },
    global: {
      // ``components`` covers the no-layer CI run (NoteCard unresolved),
      // ``stubs`` the run with module layers (NoteCard auto-imported).
      components: { NoteCard: NoteCardStub },
      stubs: { NoteCard: NoteCardStub, UPopover: PopoverStub }
    }
  })
  await flushPromises()
  return w
}

beforeEach(() => {
  authors.length = 0
  get.mockReset()
  // Layer composable: not an auto-import when CI runs without module layers;
  // with layers linked the real one runs against the mocked useApi.
  vi.stubGlobal('useClinicalNotes', () => ({
    listForOwner: async () => ((await get('/api/v1/clinical_notes/notes')) as { data: unknown[] }).data,
    createNote: vi.fn(),
    updateNote: vi.fn(),
    deleteNote: vi.fn()
  }))
  vi.stubGlobal('useNoteEditRights', () => ({ canEditNote: () => false }))
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('TreatmentNoteButton author (#1402)', () => {
  it('passes the author name and email from the API to NoteCard', async () => {
    get.mockResolvedValue({ data: [note()] })
    const w = await mountButton()
    expect(w.findAll('.note-card-stub')).toHaveLength(1)
    expect(authors[authors.length - 1]).toEqual({ id: 'u-2', full_name: 'Ana Garcia', email: 'ana@example.com' })
  })

  it('falls back to the author id when the response has no author', async () => {
    get.mockResolvedValue({ data: [note({ author: null })] })
    await mountButton()
    expect(authors[authors.length - 1]).toMatchObject({ id: 'u-2' })
  })
})
