import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { ref } from 'vue'
import type { Treatment } from '~~/app/types'
import GlobalTreatmentsStrip from '#module-layers/odontogram/frontend/components/odontogram/GlobalTreatmentsStrip.vue'

// #1626: whole-mouth / arch chips open a popover with details and delete action,
// and performed chips carry a check icon + distinct solid style.

const granted = ref<Set<string>>(new Set())

mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))

const WRITE = 'odontogram.treatments.write'

function makeTreatment(overrides: Partial<Treatment> = {}): Treatment {
  return {
    id: '00000000-0000-4000-8000-000000000101',
    clinical_type: 'other',
    scope: 'global_mouth',
    arch: null,
    status: 'existing',
    catalog_item_id: '00000000-0000-4000-8000-000000000201',
    catalog_item: {
      id: '00000000-0000-4000-8000-000000000201',
      internal_code: 'SYN-CLEAN',
      names: { en: 'Synthetic cleaning', es: 'Limpieza sintética' }
    },
    teeth: [],
    recorded_at: '2026-05-10T09:00:00Z',
    performed_at: '2026-05-11T10:30:00Z',
    performed_by: '00000000-0000-4000-8000-000000000301',
    performed_by_name: 'Dr. Alex Example',
    source_module: 'odontogram',
    created_at: '2026-05-10T09:00:00Z',
    updated_at: '2026-05-11T10:30:00Z',
    ...overrides
  }
}

async function mountStrip(props: {
  treatments: Treatment[]
  readonly?: boolean
  highlightedIds?: string[]
}) {
  const wrapper = await mountSuspended(GlobalTreatmentsStrip, {
    attachTo: document.body,
    props
  })
  await flushPromises()
  return wrapper
}

function getPopover(): HTMLElement | null {
  return document.body.querySelector('[data-testid="global-chip-popover"]')
}

beforeEach(() => {
  granted.value = new Set()
  document.body.innerHTML = ''
})

afterEach(() => {
  document.body.innerHTML = ''
})

describe('GlobalTreatmentsStrip (#1626)', () => {
  it('renders a check icon and performed style on performed chips, and striped style on planned chips', async () => {
    const performed = makeTreatment({ id: 't-performed', status: 'existing' })
    const planned = makeTreatment({
      id: 't-planned',
      status: 'planned',
      scope: 'global_arch',
      arch: 'upper',
      performed_at: null,
      performed_by_name: null,
      catalog_item: {
        id: '00000000-0000-4000-8000-000000000202',
        internal_code: 'SYN-SPLINT',
        names: { en: 'Synthetic splint', es: 'Férula sintética' }
      }
    })

    const wrapper = await mountStrip({ treatments: [performed, planned] })
    const chips = wrapper.findAll('[data-testid="global-chip"]')
    expect(chips).toHaveLength(2)

    expect(chips[0]!.classes()).toContain('global-chip-performed')
    expect(chips[0]!.find('[data-testid="global-chip-check-icon"]').exists()).toBe(true)
    expect(chips[0]!.html()).toContain('check')

    expect(chips[1]!.classes()).toContain('global-chip-planned')
    expect(chips[1]!.find('[data-testid="global-chip-check-icon"]').exists()).toBe(false)
    expect(chips[1]!.find('[data-testid="global-chip-scope-icon"]').exists()).toBe(true)

    wrapper.unmount()
  })

  it('opens a popover on click with name, status badge, date, and performer', async () => {
    const tr = makeTreatment()
    const wrapper = await mountStrip({ treatments: [tr] })

    expect(getPopover()).toBeNull()

    await wrapper.find('[data-testid="global-chip"]').trigger('click')
    await flushPromises()

    const popover = getPopover()
    expect(popover).not.toBeNull()
    expect(popover!.textContent).toMatch(/Synthetic cleaning|Limpieza sintética/)
    expect(popover!.querySelector('[data-testid="global-chip-status-badge"]')?.textContent).toMatch(/Performed|Realizado/)
    expect(popover!.textContent).toContain('Dr. Alex Example')
    expect(popover!.textContent).toContain('2026')

    wrapper.unmount()
  })

  it('shows the Delete button only when permitted and not readonly', async () => {
    const tr = makeTreatment()

    // No permission, not readonly -> hidden
    const noPerm = await mountStrip({ treatments: [tr], readonly: false })
    await noPerm.find('[data-testid="global-chip"]').trigger('click')
    await flushPromises()
    expect(getPopover()?.querySelector('[data-testid="global-chip-delete"]')).toBeNull()
    noPerm.unmount()

    // With permission, readonly -> hidden
    granted.value = new Set([WRITE])
    const readOnly = await mountStrip({ treatments: [tr], readonly: true })
    await readOnly.find('[data-testid="global-chip"]').trigger('click')
    await flushPromises()
    expect(getPopover()?.querySelector('[data-testid="global-chip-delete"]')).toBeNull()
    readOnly.unmount()

    // With permission, not readonly -> visible
    const editable = await mountStrip({ treatments: [tr], readonly: false })
    await editable.find('[data-testid="global-chip"]').trigger('click')
    await flushPromises()
    expect(getPopover()?.querySelector('[data-testid="global-chip-delete"]')).not.toBeNull()
    editable.unmount()
  })

  it('opens a popover for a planned arch chip using recorded_at and hiding performer when absent', async () => {
    const tr = makeTreatment({
      id: 't-planned-arch',
      status: 'planned',
      scope: 'global_arch',
      arch: 'lower',
      recorded_at: '2026-06-15T08:00:00Z',
      performed_at: null,
      performed_by: null,
      performed_by_name: null,
      catalog_item: {
        id: '00000000-0000-4000-8000-000000000203',
        internal_code: 'SYN-SPLINT',
        names: { en: 'Synthetic splint', es: 'Férula sintética' }
      }
    })
    const wrapper = await mountStrip({ treatments: [tr] })

    await wrapper.find('[data-testid="global-chip"]').trigger('click')
    await flushPromises()

    const popover = getPopover()
    expect(popover).not.toBeNull()
    expect(popover!.textContent).toMatch(/Synthetic splint · Lower arch|Férula sintética · Arcada inferior/)
    expect(popover!.querySelector('[data-testid="global-chip-status-badge"]')?.textContent).toMatch(/Planned|Planificado/)
    expect(popover!.textContent).toContain('2026')
    expect(popover!.textContent).not.toContain('Dr. Alex Example')

    wrapper.unmount()
  })

  it('emits delete-treatment with the treatment when Delete is clicked', async () => {
    granted.value = new Set([WRITE])
    const tr = makeTreatment()
    const wrapper = await mountStrip({ treatments: [tr], readonly: false })

    await wrapper.find('[data-testid="global-chip"]').trigger('click')
    await flushPromises()

    const delBtn = getPopover()?.querySelector<HTMLButtonElement>('[data-testid="global-chip-delete"]')
    expect(delBtn).not.toBeNull()
    delBtn!.click()
    await flushPromises()

    expect(wrapper.emitted('delete-treatment')).toEqual([[tr, wrapper.get('[data-testid="global-chip"]').text()]])
    wrapper.unmount()
  })
})
