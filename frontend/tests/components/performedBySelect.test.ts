import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import PerformedBySelect from '~~/app/components/shared/PerformedBySelect.vue'

const PROF_1 = '11111111-1111-4111-8111-111111111111'
const PROF_2 = '22222222-2222-4222-8222-222222222222'

const { authUser, professionalsList, fetchProfessionals } = vi.hoisted(() => ({
  authUser: { value: null as { id: string } | null },
  professionalsList: {
    value: [
      { id: '11111111-1111-4111-8111-111111111111', first_name: 'Clara', last_name: 'Demo' },
      { id: '22222222-2222-4222-8222-222222222222', first_name: 'Diego', last_name: 'Prueba' }
    ]
  },
  fetchProfessionals: vi.fn()
}))

mockNuxtImport('useAuth', () => () => ({
  user: ref(authUser.value)
}))

mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref(professionalsList.value),
  fetchProfessionals,
  getProfessionalFullName: (p: { first_name: string, last_name: string }) => `${p.first_name} ${p.last_name}`
}))

describe('PerformedBySelect defaultToCurrent', () => {
  beforeEach(() => {
    authUser.value = { id: PROF_1 }
    fetchProfessionals.mockReset()
    fetchProfessionals.mockResolvedValue(undefined)
  })

  it('keeps model null when defaultToCurrent is false even if logged-in user is a professional', async () => {
    const model = ref<string | null>(null)
    const wrapper = await mountSuspended(PerformedBySelect, {
      props: {
        'modelValue': model.value,
        'defaultToCurrent': false,
        'onUpdate:modelValue': (v: string | null) => {
          model.value = v
        }
      }
    })
    await flushPromises()

    expect(model.value).toBeNull()
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(wrapper.emitted('ready')).toHaveLength(1)

    wrapper.unmount()
  })

  it('pre-fills the logged-in professional when defaultToCurrent is omitted (default true)', async () => {
    const model = ref<string | null>(null)
    const wrapper = await mountSuspended(PerformedBySelect, {
      props: {
        'modelValue': model.value,
        'onUpdate:modelValue': (v: string | null) => {
          model.value = v
        }
      }
    })
    await flushPromises()

    expect(model.value).toBe(PROF_1)
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([PROF_1])
    expect(wrapper.emitted('ready')).toHaveLength(1)

    wrapper.unmount()
  })

  it('still respects an explicit defaultId when defaultToCurrent is false', async () => {
    const model = ref<string | null>(null)
    const wrapper = await mountSuspended(PerformedBySelect, {
      props: {
        'modelValue': model.value,
        'defaultToCurrent': false,
        'defaultId': PROF_2,
        'onUpdate:modelValue': (v: string | null) => {
          model.value = v
        }
      }
    })
    await flushPromises()

    expect(model.value).toBe(PROF_2)

    wrapper.unmount()
  })
})
