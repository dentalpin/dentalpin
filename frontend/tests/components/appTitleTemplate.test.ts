import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { defineComponent, h, reactive, ref } from 'vue'
import type { VueWrapper } from '@vue/test-utils'
import App from '~/app.vue'

const mockRoute = reactive({ path: '/patients' })
const childTitle = ref<string | undefined>(undefined)

mockNuxtImport('useRoute', () => () => mockRoute)
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('en')
}))

const ChildPageStub = defineComponent({
  setup() {
    useHead({ title: () => childTitle.value })
    return () => h('div')
  }
})

describe('app.vue titleTemplate (#1688)', () => {
  let wrapper: VueWrapper | undefined

  beforeEach(() => {
    mockRoute.path = '/patients'
    childTitle.value = undefined
    document.title = ''
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
  })

  function mountApp() {
    return mountSuspended(App, {
      global: {
        stubs: {
          UApp: { template: '<div><slot /></div>' },
          NuxtLayout: { template: '<div><slot /></div>' },
          NuxtPage: ChildPageStub
        }
      }
    })
  }

  it('formats page titles as "%s · DentalPin" and falls back to plain "DentalPin"', async () => {
    wrapper = await mountApp()
    await vi.waitFor(() => expect(document.title).toBe('DentalPin'))

    childTitle.value = 'María G.'
    await vi.waitFor(() => expect(document.title).toBe('María G. · DentalPin'))

    childTitle.value = undefined
    await vi.waitFor(() => expect(document.title).toBe('DentalPin'))
  })

  it('keeps public /p/... pages opted out of the DentalPin title template', async () => {
    mockRoute.path = '/p/booking/clinic-1'
    childTitle.value = 'Book at Synthetic Clinic'
    wrapper = await mountApp()

    await vi.waitFor(() => expect(document.title).toBe('Book at Synthetic Clinic'))

    mockRoute.path = '/p/budget/token-1'
    childTitle.value = undefined
    await vi.waitFor(() => expect(document.title).toBe('DentalPin'))
  })
})
