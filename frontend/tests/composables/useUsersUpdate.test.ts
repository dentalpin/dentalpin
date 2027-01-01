import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { changedUserFields } from '~/utils/userUpdate'
import { useUsers } from '~/composables/useUsers'

const { put, post, add } = vi.hoisted(() => ({ put: vi.fn(), post: vi.fn(), add: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ put, post }))
mockNuxtImport('useToast', () => () => ({ add }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))

describe('editing users', () => {
  beforeEach(() => add.mockClear())

  it('sends only changed fields from the loaded user', () => {
    const user = { id: '1', email: 'legacy@placeholder.local', first_name: 'Test', last_name: 'Old', role: 'dentist' as const, is_active: true, is_professional: true, created_at: '' }
    expect(changedUserFields(user, { ...user, last_name: 'New' })).toEqual({ last_name: 'New' })
    expect(changedUserFields(user, { ...user, email: 'test@example.org' })).toEqual({ email: 'test@example.org' })
  })

  it('sends the colegiado number only when it changed, and an empty string to clear it', () => {
    const user = { id: '1', email: 'test@example.org', first_name: 'Test', last_name: 'User', role: 'dentist' as const, is_active: true, is_professional: true, professional_id: '28/1', created_at: '' }
    expect(changedUserFields(user, { ...user, professional_id: '28/1' })).toEqual({})
    expect(changedUserFields(user, { ...user, professional_id: '28/2' })).toEqual({ professional_id: '28/2' })
    expect(changedUserFields(user, { ...user, professional_id: '' })).toEqual({ professional_id: '' })
    expect(changedUserFields({ ...user, professional_id: null }, { ...user, professional_id: '' })).toEqual({})
  })

  it('preserves the explicit professional switch when the role changes', () => {
    const dentist = { id: '1', email: 'test@example.org', first_name: 'Test', last_name: 'User', role: 'dentist' as const, is_active: true, is_professional: true, created_at: '' }
    const receptionist = { ...dentist, role: 'receptionist' as const, is_professional: false }
    expect(changedUserFields(dentist, { ...dentist, role: 'admin', is_professional: true })).toEqual({ role: 'admin', is_professional: true })
    expect(changedUserFields(receptionist, { ...receptionist, role: 'dentist', is_professional: false })).toEqual({ role: 'dentist', is_professional: false })
  })

  it('shows the validation detail returned by the server on a 422', async () => {
    put.mockRejectedValueOnce({ statusCode: 422, data: { detail: [{ loc: ['body', 'email'], msg: 'Invalid email' }] } })
    await useUsers().updateUser('1', { email: 'invalid' })
    expect(add).toHaveBeenCalledWith(expect.objectContaining({ description: 'email: Invalid email', color: 'error' }))
  })
  it('shows why the server refused a change, an access link or a new user (403)', async () => {
    const refused = { statusCode: 403, data: { detail: 'Only an administrator of all clinics' } }
    put.mockRejectedValueOnce(refused)
    await useUsers().updateUser('1', { first_name: 'New' })
    post.mockRejectedValueOnce(refused)
    await useUsers().createInviteLink('1')
    post.mockRejectedValueOnce(refused)
    await useUsers().createUser({ email: 'a@b.test', first_name: 'N', last_name: 'U', role: 'admin' })
    expect(add).toHaveBeenCalledTimes(3)
    expect(add).toHaveBeenNthCalledWith(1, expect.objectContaining({ description: refused.data.detail, color: 'error' }))
    expect(add).toHaveBeenNthCalledWith(2, expect.objectContaining({ description: refused.data.detail, color: 'error' }))
    expect(add).toHaveBeenNthCalledWith(3, expect.objectContaining({ description: refused.data.detail, color: 'error' }))
  })
})
