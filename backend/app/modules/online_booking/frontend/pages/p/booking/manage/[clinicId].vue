<script setup lang="ts">
/**
 * Patient "manage my appointment" page (online_booking layer). Mounted at
 * `/p/booking/manage/<clinicId>#t=<signed token>&i=cancel|change`, opened from
 * the buttons of the confirmation and reminder emails (#1727).
 *
 * - The token lives in the URL fragment and is stripped on load; it is only
 *   ever sent in a request body.
 * - Opening the page changes nothing (mail scanners open links). Cancelling
 *   needs an explicit button, once.
 * - "Change" asks for another time. The current appointment stays as it is
 *   until reception accepts the new one.
 * - Only the date, time and clinic name are shown: no treatment, professional,
 *   cabinet, notes or patient data.
 */
import {
  usePublicBooking,
  type ManageMeta,
  type PublicBookingConfig
} from '../../../../composables/usePublicBooking'
import { PublicBookingError } from '../../../../utils/publicBookingError'
import {
  accentForeground,
  apiLanguage,
  splitDayParts,
  takeManageFragment,
  todayIn,
  validClinicId
} from '../../../../utils/publicBooking'
import { intlLocale } from '~~/app/utils/intlLocale'

definePageMeta({ layout: 'public', publicChrome: false })
useHead({ meta: [{ name: 'referrer', content: 'no-referrer' }] })

const route = useRoute()
const { t, locale, locales, loadLocaleMessages } = useI18n()
const SUPPORTED = ['en', 'es', 'fr', 'pt', 'ta', 'te', 'hi', 'de', 'pl', 'it', 'hu', 'ar', 'fa']

const clinicId = computed(() => String(route.params.clinicId || ''))
const validClinic = validClinicId(clinicId.value)
const api = usePublicBooking(clinicId.value)

type Stage = 'loading' | 'invalid' | 'open' | 'cancelled' | 'requested'
const stage = ref<Stage>(validClinic ? 'loading' : 'invalid')
const mode = ref<'cancel' | 'change'>('cancel')
const token = ref('')
const meta = ref<ManageMeta | null>(null)
const config = ref<PublicBookingConfig | null>(null)
const logoFailed = ref(false)
const busy = ref(false)
const errorKey = ref('')

const days = ref<{ date: string, starts: string[] }[]>([])
const chosenDay = ref('')
const chosen = ref('')
const loadingSlots = ref(false)

const accent = computed(() => {
  const value = config.value?.branding.accent_color || ''
  return /^#[0-9a-f]{6}$/i.test(value) ? value : '#127f83'
})
const clinicName = computed(() => config.value?.clinic_name || meta.value?.clinic_name || '')
const showLogo = computed(() => Boolean(config.value?.branding.logo_url) && !logoFailed.value)
const hideClinicName = computed(() => showLogo.value && Boolean(config.value?.branding.logo_includes_name))
watch(() => config.value?.branding.logo_url, () => {
  logoFailed.value = false
})
const textDir = computed(() => {
  const active = (locales.value as { code: string, dir?: string }[]).find(item => item.code === locale.value)
  return active?.dir === 'rtl' ? 'rtl' : 'ltr'
})
const languageItems = computed(() => (locales.value as { code: string, name?: string }[])
  .filter(item => SUPPORTED.includes(item.code))
  .map(item => ({ label: item.name || item.code, value: item.code })))

async function setLanguage(code: string) {
  if (!SUPPORTED.includes(code) || code === locale.value) return
  await loadLocaleMessages(code as never)
  locale.value = code as never
}

const zone = computed(() => meta.value?.timezone || 'UTC')
function format(iso: string, options: Intl.DateTimeFormatOptions) {
  return new Intl.DateTimeFormat(intlLocale(locale.value), { timeZone: zone.value, ...options }).format(new Date(iso))
}
const when = computed(() => meta.value
  ? format(meta.value.start_time, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' })
  : '')
const phoneHref = computed(() => meta.value?.clinic_phone ? `tel:${meta.value.clinic_phone.replace(/[^\d+]/g, '')}` : '')

const secondaryAccentStyle = computed(() => accentForeground(accent.value) === '#ffffff'
  ? { borderColor: accent.value, color: accent.value }
  : {})

function downloadIcs() {
  const content = meta.value?.calendar?.content
  if (!content) return
  const blob = new Blob([content], { type: 'text/calendar;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'appointment.ics'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}

function fail(error: unknown) {
  const status = error instanceof PublicBookingError ? error.status : 0
  errorKey.value = status === 409 ? 'conflict' : status === 429 ? 'rateLimited' : 'error'
}

async function loadSlots() {
  if (!meta.value?.reason) return
  loadingSlots.value = true
  try {
    const from = todayIn(zone.value)
    const result = await api.availability(from, 14, meta.value.reason)
    days.value = result.days.filter(item => item.starts.length > 0)
    chosenDay.value = days.value[0]?.date || ''
    chosen.value = ''
  } catch (error) {
    fail(error)
  } finally {
    loadingSlots.value = false
  }
}

const parts = computed(() => splitDayParts(days.value.find(item => item.date === chosenDay.value)?.starts || [], zone.value))

async function chooseMode(next: 'cancel' | 'change') {
  mode.value = next
  errorKey.value = ''
  if (next === 'change' && !days.value.length) await loadSlots()
}

async function cancelAppointment() {
  if (busy.value) return
  busy.value = true
  errorKey.value = ''
  try {
    await api.manageCancel(token.value)
    stage.value = 'cancelled'
  } catch (error) {
    if (error instanceof PublicBookingError && error.status === 410) stage.value = 'invalid'
    else fail(error)
  } finally {
    busy.value = false
  }
}

async function requestChange() {
  if (busy.value || !chosen.value) return
  busy.value = true
  errorKey.value = ''
  try {
    await api.manageChange(token.value, chosen.value, apiLanguage(locale.value))
    stage.value = 'requested'
  } catch (error) {
    if (error instanceof PublicBookingError && error.status === 410) stage.value = 'invalid'
    else {
      fail(error)
      if (errorKey.value === 'conflict') await loadSlots()
    }
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  if (locale.value === 'pt-BR') await setLanguage('pt')
  const taken = takeManageFragment()
  if (!validClinic || !taken) {
    stage.value = 'invalid'
    return
  }
  mode.value = taken.intent
  token.value = taken.token
  config.value = await api.config().catch(() => null)
})

watch([token, locale], async ([signedToken, language], _, onCleanup) => {
  if (!signedToken || (stage.value !== 'loading' && stage.value !== 'open')) return
  // Hide the previous language's download and ignore out-of-order replies.
  if (meta.value) meta.value.calendar = null
  let superseded = false
  onCleanup(() => {
    superseded = true
  })
  try {
    const info = await api.manageMeta(signedToken, language)
    if (superseded || (stage.value !== 'loading' && stage.value !== 'open')) return
    const initial = stage.value === 'loading'
    meta.value = info
    stage.value = 'open'
    if (!info.can_change) mode.value = 'cancel'
    if (initial && mode.value === 'change') await loadSlots()
  } catch (error) {
    if (superseded || (stage.value !== 'loading' && stage.value !== 'open')) return
    if (stage.value === 'loading' || (error instanceof PublicBookingError && error.status === 410)) {
      stage.value = 'invalid'
    } else {
      fail(error)
    }
  }
})

useHead({ title: () => config.value?.clinic_name || meta.value?.clinic_name || t('onlineBooking.manage.title') })
</script>

<template>
  <main
    class="mx-auto w-full max-w-xl space-y-5 px-4 py-6"
    :dir="textDir"
    :style="{ '--booking-accent': accent }"
  >
    <header class="flex items-center justify-between gap-3">
      <div class="flex min-w-0 items-center gap-3">
        <img
          v-if="showLogo"
          :src="config!.branding.logo_url!"
          :alt="hideClinicName ? clinicName : ''"
          class="max-h-12 max-w-40 object-contain"
          data-testid="manage-logo"
          @error="logoFailed = true"
        >
        <span
          v-if="!hideClinicName"
          class="truncate font-semibold"
          data-testid="manage-clinic-name"
        >{{ clinicName }}</span>
      </div>
      <label class="flex items-center gap-2 text-sm">
        <span class="sr-only">{{ t('onlineBooking.public.language') }}</span>
        <select
          :value="locale"
          class="rounded-md border border-[var(--ui-border)] bg-[var(--ui-bg)] px-2 py-1"
          @change="setLanguage(($event.target as HTMLSelectElement).value)"
        >
          <option
            v-for="item in languageItems"
            :key="item.value"
            :value="item.value"
          >{{ item.label }}</option>
        </select>
      </label>
    </header>

    <USkeleton
      v-if="stage === 'loading'"
      class="h-40 w-full"
    />

    <section
      v-else-if="stage === 'invalid'"
      class="space-y-3 text-center"
    >
      <h1 class="text-xl font-semibold">
        {{ t('onlineBooking.manage.invalidTitle') }}
      </h1>
      <p class="text-[var(--ui-text-muted)]">
        {{ t('onlineBooking.manage.invalid') }}
      </p>
    </section>

    <section
      v-else-if="stage === 'cancelled'"
      class="space-y-3 text-center"
    >
      <h1 class="text-xl font-semibold">
        {{ t('onlineBooking.manage.cancelledTitle') }}
      </h1>
      <p class="text-[var(--ui-text-muted)]">
        {{ t('onlineBooking.manage.cancelled') }}
      </p>
    </section>

    <section
      v-else-if="stage === 'requested'"
      class="space-y-3 text-center"
    >
      <h1 class="text-xl font-semibold">
        {{ t('onlineBooking.manage.requestedTitle') }}
      </h1>
      <p class="text-[var(--ui-text-muted)]">
        {{ t('onlineBooking.manage.requested') }}
      </p>
    </section>

    <section
      v-else-if="meta"
      class="space-y-5"
    >
      <div class="space-y-1">
        <h1 class="text-xl font-semibold">
          {{ t('onlineBooking.manage.title') }}
        </h1>
        <p class="text-sm text-[var(--ui-text-muted)]">
          {{ t('onlineBooking.manage.current') }}
        </p>
        <p class="text-lg font-semibold">
          {{ when }}
        </p>
      </div>

      <div
        v-if="meta.calendar"
        data-testid="manage-calendar"
        class="space-y-3 rounded-md border border-[var(--ui-border)] p-4"
      >
        <h2 class="font-semibold">
          {{ t('onlineBooking.manage.calendarTitle') }}
        </h2>
        <div class="flex flex-col gap-2.5">
          <a
            v-if="meta.calendar.google_url"
            :href="meta.calendar.google_url"
            target="_blank"
            rel="noopener noreferrer"
            data-testid="manage-calendar-google"
            class="block w-full rounded-md px-4 py-2.5 text-center font-medium"
            :style="{ backgroundColor: accent, color: accentForeground(accent) }"
          >
            {{ t('onlineBooking.manage.calendarGoogle') }}
          </a>
          <button
            type="button"
            data-testid="manage-calendar-ics"
            class="w-full rounded-md border border-[var(--ui-border)] px-4 py-2.5 text-center font-medium"
            :style="secondaryAccentStyle"
            @click="downloadIcs"
          >
            {{ t('onlineBooking.manage.calendarIcs') }}
          </button>
        </div>
        <p class="text-xs text-[var(--ui-text-muted)]">
          {{ t('onlineBooking.manage.calendarNote') }}
        </p>
      </div>

      <div
        v-if="meta.status === 'late'"
        class="space-y-3 rounded-md border border-[var(--ui-border)] p-4"
      >
        <p>{{ t('onlineBooking.manage.late') }}</p>
        <a
          v-if="phoneHref"
          :href="phoneHref"
          class="inline-block rounded-md px-4 py-2 font-medium"
          :style="{ backgroundColor: accent, color: accentForeground(accent) }"
        >{{ t('onlineBooking.manage.callClinic') }} {{ meta.clinic_phone }}</a>
      </div>

      <template v-else>
        <div class="flex flex-wrap gap-2">
          <button
            type="button"
            class="rounded-md border px-3 py-1.5 text-sm"
            :class="mode === 'cancel' ? '' : 'border-[var(--ui-border)]'"
            :style="mode === 'cancel' ? { backgroundColor: accent, borderColor: accent, color: accentForeground(accent) } : {}"
            @click="chooseMode('cancel')"
          >
            {{ t('onlineBooking.manage.optionCancel') }}
          </button>
          <button
            v-if="meta.can_change"
            type="button"
            class="rounded-md border px-3 py-1.5 text-sm"
            :class="mode === 'change' ? '' : 'border-[var(--ui-border)]'"
            :style="mode === 'change' ? { backgroundColor: accent, borderColor: accent, color: accentForeground(accent) } : {}"
            @click="chooseMode('change')"
          >
            {{ t('onlineBooking.manage.optionChange') }}
          </button>
        </div>

        <div
          v-if="mode === 'cancel'"
          class="space-y-3 rounded-md border border-[var(--ui-border)] p-4"
        >
          <p>{{ t('onlineBooking.manage.cancelQuestion') }}</p>
          <button
            type="button"
            data-testid="manage-cancel"
            class="rounded-md px-4 py-2 font-medium disabled:opacity-60"
            :style="{ backgroundColor: accent, color: accentForeground(accent) }"
            :disabled="busy"
            @click="cancelAppointment"
          >
            {{ t('onlineBooking.manage.cancelButton') }}
          </button>
          <p
            v-if="!meta.can_change"
            class="text-sm text-[var(--ui-text-muted)]"
          >
            {{ t('onlineBooking.manage.changeByPhone') }}
            <a
              v-if="phoneHref"
              :href="phoneHref"
              class="underline"
            >{{ meta.clinic_phone }}</a>
          </p>
        </div>

        <div
          v-else
          class="space-y-4 rounded-md border border-[var(--ui-border)] p-4"
        >
          <p class="text-sm">
            {{ t('onlineBooking.manage.changeIntro') }}
          </p>
          <USkeleton
            v-if="loadingSlots"
            class="h-24 w-full"
          />
          <p
            v-else-if="!days.length"
            class="text-sm text-[var(--ui-text-muted)]"
          >
            {{ t('onlineBooking.manage.noSlots') }}
          </p>
          <template v-else>
            <div class="flex flex-wrap gap-2">
              <button
                v-for="item in days"
                :key="item.date"
                type="button"
                class="rounded-md border px-2 py-1.5 text-sm"
                :class="item.date === chosenDay ? '' : 'border-[var(--ui-border)]'"
                :style="item.date === chosenDay ? { backgroundColor: accent, borderColor: accent, color: accentForeground(accent) } : {}"
                @click="chosenDay = item.date; chosen = ''"
              >
                {{ format(`${item.date}T12:00:00Z`, { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' }) }}
              </button>
            </div>
            <div
              v-for="group in [{ key: 'morning', list: parts.morning }, { key: 'afternoon', list: parts.afternoon }]"
              :key="group.key"
            >
              <template v-if="group.list.length">
                <h2 class="mb-1 text-sm font-medium">
                  {{ t(`onlineBooking.public.${group.key}`) }}
                </h2>
                <div class="flex flex-wrap gap-2">
                  <button
                    v-for="start in group.list"
                    :key="start"
                    type="button"
                    data-testid="manage-slot"
                    class="rounded-md border px-3 py-1.5 text-sm"
                    :class="start === chosen ? '' : 'border-[var(--ui-border)]'"
                    :style="start === chosen ? { backgroundColor: accent, borderColor: accent, color: accentForeground(accent) } : {}"
                    @click="chosen = start"
                  >
                    {{ format(start, { hour: '2-digit', minute: '2-digit' }) }}
                  </button>
                </div>
              </template>
            </div>
            <button
              type="button"
              data-testid="manage-change"
              class="rounded-md px-4 py-2 font-medium disabled:opacity-50"
              :style="{ backgroundColor: accent, color: accentForeground(accent) }"
              :disabled="busy || !chosen"
              @click="requestChange"
            >
              {{ t('onlineBooking.manage.changeButton') }}
            </button>
          </template>
        </div>
      </template>

      <p
        v-if="errorKey"
        class="text-sm text-[var(--ui-error)]"
        role="alert"
      >
        {{ t(`onlineBooking.manage.${errorKey}`) }}
      </p>
    </section>
  </main>
</template>
