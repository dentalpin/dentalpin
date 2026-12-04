import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import NoteCard from '../../../backend/app/modules/clinical_notes/frontend/components/NoteCard.vue'

mockNuxtImport('useApi', () => () => ({ raw: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, unknown>) =>
    key === 'clinicalNotes.linked.removed' ? `${params?.label} (removed)` : key,
  locale: ref('en')
}))
// Layer composable: CI's frontend-test runs without module layers.
vi.stubGlobal('useNoteTypeMeta', () => ({
  metaFor: () => ({ color: 'success', icon: 'i-lucide-syringe', labelKey: 'type', templateCategory: 'general' })
}))

function mount(removed: boolean) {
  return mountSuspended(NoteCard, {
    props: {
      noteId: 'n-1',
      noteType: 'treatment',
      body: 'Patient declined crown',
      createdAt: new Date().toISOString(),
      author: { id: 'u-1', full_name: 'Dr X' },
      linked: { kind: 'treatment', id: 't-1', label: 'Crown', tooth_number: null, removed }
    }
  })
}

describe('NoteCard on a removed owner (#1401)', () => {
  it('labels the chip as removed and offers no link to the gone owner', async () => {
    const w = await mount(true)
    expect(w.text()).toContain('Crown (removed)')
    expect(w.find('button[aria-label="clinicalNotes.actions.openLinked"]').exists()).toBe(false)
  })

  it('keeps the plain chip and the link for a live owner', async () => {
    const w = await mount(false)
    expect(w.text()).toContain('Crown')
    expect(w.text()).not.toContain('(removed)')
    expect(w.find('button[aria-label="clinicalNotes.actions.openLinked"]').exists()).toBe(true)
  })
})
