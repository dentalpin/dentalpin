import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import EmailBranding from '#module-layers/notifications/frontend/components/settings/EmailBranding.vue'
import { emailPreview } from '#module-layers/notifications/frontend/utils/emailPreview'

const { api } = vi.hoisted(() => ({ api: { get: vi.fn(), put: vi.fn(), post: vi.fn() } }))
mockNuxtImport('useApi', () => () => api)
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))

describe('email design', () => {
  it('keeps only an embedded PNG and strips navigation and remote images', () => {
    const source = '<img class="logo" alt="Example" src="data:image/png;base64,AAAA"><a href="https://example.invalid">Go</a><img src="https://example.invalid/image"><script>alert()</script>'
    const result = emailPreview(source)
    expect(result).toContain('img-src data:')
    expect(result).toContain('src="data:image/png;base64,AAAA"')
    expect(result).not.toContain('example.invalid')
    expect(result).not.toContain('<script')
    expect(emailPreview(source.replace('image/png', 'image/svg+xml'))).not.toContain('src=')
  })

  it('copies booking only on request, validates before save and can restore defaults', async () => {
    const current = { accent_color: null, logo: null }
    const booking = { accent_color: '#153822', logo: null }
    api.get.mockResolvedValue({ data: { current, booking } })
    api.post.mockResolvedValue({ data: '<p>Example</p>' })
    api.put.mockImplementation((_path, value) => ({ data: value }))
    const wrapper = await mountSuspended(EmailBranding, {
      props: { clinicId: 'demo' },
      global: { stubs: {
        UCard: { template: '<section><slot /></section>' },
        UButton: { template: '<button><slot /></button>' },
        UInput: { props: ['modelValue'], emits: ['update:modelValue'], template: '<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)">' },
        USkeleton: true
      } }
    })
    await flushPromises()
    const control = (key: string) => wrapper.findAll('button').find(item => item.text().endsWith(key))!
    expect(wrapper.get('#email-logo').attributes('accept')).toBe('.png,.jpg,.jpeg,image/png,image/jpeg')
    expect(wrapper.text()).toContain('PNG (.png) · JPEG (.jpg, .jpeg)')
    const input = wrapper.get('#email-accent')
    expect(input.element).toHaveProperty('value', '')
    await control('copy').trigger('click')
    expect(input.element).toHaveProperty('value', booking.accent_color)
    await input.setValue('#abc')
    expect(wrapper.get('[role="alert"]').text()).toContain('invalidColor')
    expect(control('save').attributes('disabled')).toBeDefined()
    await input.setValue(booking.accent_color)
    await vi.waitFor(() => expect(wrapper.find('iframe').exists()).toBe(true))
    expect(wrapper.get('iframe').attributes('sandbox')).toBe('')
    expect(api.put).not.toHaveBeenCalled()
    await control('save').trigger('click')
    await flushPromises()
    expect(api.put).toHaveBeenCalledWith('/api/v1/notifications/email-branding', booking, expect.objectContaining({ query: { clinic_id: 'demo' } }))
    await control('reset').trigger('click')
    await vi.waitFor(() => expect(wrapper.find('iframe').exists()).toBe(true))
    await control('save').trigger('click')
    expect(api.put).toHaveBeenLastCalledWith('/api/v1/notifications/email-branding', current, expect.anything())
    wrapper.unmount()
  })
})
