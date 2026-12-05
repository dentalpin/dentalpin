import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { describe, expect, it, vi } from 'vitest'
import { changedUserFields } from '~/utils/userUpdate'
import { useUsers } from '~/composables/useUsers'

const { put, add } = vi.hoisted(() => ({ put: vi.fn(), add: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ put }))
mockNuxtImport('useToast', () => () => ({ add }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))

describe('editing users', () => {
  it('sends only changed fields from the loaded user', () => {
    const user = { id: '1', email: 'legacy@placeholder.local', first_name: 'Test', last_name: 'Old', role: 'dentist' as const, is_active: true, is_professional: true, created_at: '' }
    expect(changedUserFields(user, { ...user, last_name: 'New' })).toEqual({ last_name: 'New' })
    expect(changedUserFields(user, { ...user, email: 'test@example.org' })).toEqual({ email: 'test@example.org' })
  })

  it('shows the validation detail returned by the server on a 422', async () => {
    put.mockRejectedValueOnce({ statusCode: 422, data: { detail: [{ loc: ['body', 'email'], msg: 'Invalid email' }] } })
    await useUsers().updateUser('1', { email: 'invalid' })
    expect(add).toHaveBeenCalledWith(expect.objectContaining({ description: 'email: Invalid email', color: 'error' }))
  })
})
