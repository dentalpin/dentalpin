import { mount } from '@vue/test-utils'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { expect, it, vi } from 'vitest'
import { ref } from 'vue'
import UsersPage from '~/components/settings/pages/UsersPage.vue'

const { updateUser } = vi.hoisted(() => ({ updateUser: vi.fn() }))
mockNuxtImport('useAuth', () => () => ({ user: ref({ id: 'admin' }) }))
mockNuxtImport('usePermissions', () => () => ({ isAdmin: ref(true) }))
mockNuxtImport('useMfa', () => () => ({ request: vi.fn(), message: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useUsers', () => () => ({
  users: ref([]), isLoading: ref(false), availableRoles: [], fetchUsers: vi.fn(), updateUser
}))

it('closes an unchanged edit without an update request', async () => {
  const page = mount(UsersPage, { global: { stubs: { UButton: true, UModal: true, UserCreateModal: true } } })
  const state = page.vm.$.setupState
  state.openEdit({ id: '1', email: 'test@example.org', first_name: 'Test', last_name: 'User', role: 'dentist', is_active: true, is_professional: true })
  await state.handleUpdate()
  expect(updateUser).not.toHaveBeenCalled()
  expect(state.showEdit).toBe(false)
  expect(state.editing).toBeNull()
  page.unmount()
})
