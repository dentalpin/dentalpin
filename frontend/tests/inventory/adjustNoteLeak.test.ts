import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import InventoryPage from '#module-layers/inventory/frontend/pages/inventory/index.vue'

// #1808: the quick +/- buttons fell back to the stock-adjust popover's shared
// note, and Apply closed the popover without clearing it. A note typed for
// item A was saved on every later +/- click of any item.

const { adjustSpy } = vi.hoisted(() => ({ adjustSpy: vi.fn() }))

const item = (id: string, name: string) => ({
  id, name, category: 'consumables', unit: 'units', stock_quantity: '10', min_quantity: '1',
  unit_cost: null, notes: null, is_active: true, low_stock: false
})
const rows = [item('it-A', 'Gloves'), item('it-B', 'Masks')]

vi.mock('#module-layers/inventory/frontend/composables/useInventory', () => ({
  useInventory: () => ({
    list: async () => ({ data: rows, total: 2 }),
    valuation: async () => ({ data: { total_value: '0' } }),
    adjust: async (id: string, delta: number, opts: unknown) => {
      adjustSpy(id, delta, opts)
      return { data: rows.find(r => r.id === id) }
    },
    movements: async () => ({ data: [], total: 0 }),
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn()
  })
}))
mockNuxtImport('useI18n', () => () => ({ t: (k: string) => k }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))

beforeEach(() => adjustSpy.mockReset())

describe('inventory stock-adjust note (#1808)', () => {
  it('a note applied to row A is not sent with a later quick +/- on any row', async () => {
    const w = await mountSuspended(InventoryPage)
    await flushPromises()
    const vm = w.vm as unknown as {
      onPopoverToggle: (open: boolean, id: string) => void
      applyDelta: (row: unknown) => Promise<void>
      adjustNote: string
      adjustReason: string
      deltaValue: number | null
    }

    // Popover on row A: type a delta and a note, press Apply.
    vm.onPopoverToggle(true, 'it-A')
    vm.adjustNote = 'box arrived damaged'
    vm.deltaValue = 5
    await vm.applyDelta(rows[0])
    await flushPromises()
    expect(adjustSpy.mock.calls[0]).toEqual(['it-A', 5, { reason: 'adjustment', note: 'box arrived damaged' }])

    // Then the quick "+" of row B and "−" of row A.
    await w.findAll('button[aria-label="inventory.increment"]')[1]!.trigger('click')
    await flushPromises()
    await w.findAll('button[aria-label="inventory.decrement"]')[0]!.trigger('click')
    await flushPromises()

    expect(adjustSpy.mock.calls.slice(1)).toEqual([
      ['it-B', 1, { reason: 'restock', note: undefined }],
      ['it-A', -1, { reason: 'consumption', note: undefined }]
    ])
    // Apply cleared the popover's form for the next row.
    expect(vm.adjustNote).toBe('')
    w.unmount()
  })

  it('a note typed and then cancelled is not sent with a quick +', async () => {
    const w = await mountSuspended(InventoryPage)
    await flushPromises()
    const vm = w.vm as unknown as { onPopoverToggle: (open: boolean, id: string) => void, adjustNote: string }

    vm.onPopoverToggle(true, 'it-A')
    vm.adjustNote = 'typed, then dismissed'
    vm.onPopoverToggle(false, 'it-A')
    await w.findAll('button[aria-label="inventory.increment"]')[0]!.trigger('click')
    await flushPromises()

    expect(adjustSpy.mock.calls).toEqual([['it-A', 1, { reason: 'restock', note: undefined }]])
    w.unmount()
  })
})
