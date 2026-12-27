import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import CatalogSettingsPage from '#module-layers/catalog/frontend/pages/settings/catalog/index.vue'
import { useCatalog } from '#module-layers/catalog/frontend/composables/useCatalog'

// #1932: deleting a category only deactivates it and keeps its treatments,
// which stay offered in every picker. The settings page grouped items by the
// active categories only, so those treatments vanished from the one place
// where they can be edited, moved or deactivated.

const active = { id: 'cat-active', key: 'conservative', names: { en: 'Conservative' }, display_order: 1, is_active: true, is_system: false }
const deleted = { id: 'cat-deleted', key: 'aesthetics', names: { en: 'Aesthetics' }, display_order: 2, is_active: false, is_system: false }
let categories: unknown[] = [active]
const items = [
  { id: 'i-1', internal_code: 'OBT-01', category_id: 'cat-active', names: { en: 'Filling' }, default_price: 60, is_active: true, is_system: false },
  // Its category was deleted: GET /categories (active only) no longer lists it.
  { id: 'i-2', internal_code: 'BLQ-1', category_id: 'cat-deleted', names: { en: 'Bleaching' }, default_price: 200, is_active: true, is_system: false }
]

const get = vi.fn(async (url: string) => {
  if (url.startsWith('/api/v1/catalog/categories')) return { data: categories }
  return { data: items, total: items.length, page: 1, page_size: 500 }
})
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true, isAdmin: ref(true) }))
// CI's frontend-test registers no module layers, so useCatalog is not
// auto-imported there: provide the real composable as a global. With the
// layers registered the auto-import resolves to the same function.
vi.stubGlobal('useCatalog', useCatalog)
afterAll(() => vi.unstubAllGlobals())

async function mountPage() {
  const wrapper = await mountSuspended(CatalogSettingsPage)
  await flushPromises()
  return wrapper
}

// The item tables of collapsed groups are hidden with v-show.
function visibleCodes(wrapper: Awaited<ReturnType<typeof mountPage>>): string[] {
  return wrapper.findAll('tbody tr')
    .filter(row => !(row.element.closest('[style*="display: none"]')))
    .map(row => row.find('td').text())
}

describe('catalog settings page, treatments of a deleted category (#1932)', () => {
  it('lists them in their own expanded group next to the active categories', async () => {
    categories = [active]
    const wrapper = await mountPage()

    expect(visibleCodes(wrapper)).toEqual(['OBT-01', 'BLQ-1'])
    expect(wrapper.text()).toContain('Conservative')
    expect(wrapper.text()).toContain('catalog.inactiveCategoryGroup')
  })

  it('does not show an inactive category as a group of its own', async () => {
    // The categories modal loads inactive ones into the same shared state.
    categories = [active, deleted]
    const wrapper = await mountPage()

    expect(visibleCodes(wrapper)).toEqual(['OBT-01', 'BLQ-1'])
    expect(wrapper.text()).not.toContain('Aesthetics')
    expect(wrapper.text()).toContain('catalog.inactiveCategoryGroup')
  })
})
