<script setup lang="ts">
import { fr, es, en, pt, pt_br, de, hu, pl, it, ar, fa_ir, zh_cn } from '@nuxt/ui/locale'
import { intlLocale } from '~/utils/intlLocale'

const { t, locale } = useI18n()
const route = useRoute()

const isPublicPage = computed(() => {
  const path = route.path ?? ''
  return path === '/p' || path.startsWith('/p/')
})

function formatAppTitle(titleChunk?: string) {
  return titleChunk && titleChunk !== 'DentalPin' ? `${titleChunk} · DentalPin` : 'DentalPin'
}

// @nuxt/ui does not ship Tamil or Telugu locales yet; fall back to English for
// built-in UI labels while vue-i18n still serves the app's ta/te messages.
// Persian keeps Nuxt UI's fa_ir labels and RTL direction, but its Intl
// tag (passed to reka-ui's date and number components) is the same
// Gregorian, Latin-digit tag the rest of the app uses for fa.
const fa = extendLocale(fa_ir, { code: intlLocale('fa') })
const nuxtUILocales: Record<string, typeof en> = { en, fr, es, pt, 'pt-BR': pt_br, de, hu, pl, it, ar, fa, 'zh-CN': zh_cn, 'ta': en, 'te': en, 'hi': en }
const nuxtUILocale = computed(() => nuxtUILocales[locale.value] || en)

// Direction comes from the Nuxt UI locale entry (ar and fa have dir: 'rtl').
const htmlDir = computed(() => nuxtUILocale.value.dir ?? 'ltr')

useHead(() => ({
  titleTemplate: isPublicPage.value ? null : formatAppTitle,
  meta: [
    { name: 'viewport', content: 'width=device-width, initial-scale=1' }
  ],
  link: [
    { rel: 'icon', href: '/favicon.ico' }
  ],
  htmlAttrs: {
    lang: locale.value,
    dir: htmlDir.value
  }
}))

useSeoMeta({
  title: 'DentalPin',
  description: t('app.tagline')
})
</script>

<template>
  <UApp :locale="nuxtUILocale">
    <NuxtLayout>
      <NuxtPage />
    </NuxtLayout>
  </UApp>
</template>
