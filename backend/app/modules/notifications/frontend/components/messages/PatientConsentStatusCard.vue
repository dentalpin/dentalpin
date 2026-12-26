<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import { intlLocale } from '~~/app/utils/intlLocale'
import {
  useMessageLogs,
  type ChannelConsentState,
  type PatientConsentStatus
} from '../../composables/useMessageLogs'
import {
  channelIcon,
  formatTemplateLabel,
  type BadgeColor
} from '../../utils/messageFormatting'

const props = withDefaults(defineProps<{
  patientId: string
  compact?: boolean
}>(), {
  compact: false
})

const { t, te, locale } = useI18n()
const { can } = usePermissions()
const { getPatientConsentStatus } = useMessageLogs()

const canReadPrefs = computed(() => can(PERMISSIONS.notifications.preferencesRead))
const canEditPrefs = computed(() => can(PERMISSIONS.notifications.preferencesWrite))

const statusData = ref<PatientConsentStatus | null>(null)
const loading = ref(false)
const loadError = ref(false)

let requestId = 0

async function fetchStatus(id: string) {
  if (!canReadPrefs.value || !id) {
    statusData.value = null
    return
  }
  const current = ++requestId
  loading.value = true
  loadError.value = false
  try {
    const res = await getPatientConsentStatus(id)
    if (current === requestId) statusData.value = res.data
  } catch {
    if (current === requestId) {
      statusData.value = null
      loadError.value = true
    }
  } finally {
    if (current === requestId) loading.value = false
  }
}

watch(() => [props.patientId, canReadPrefs.value] as const, ([id]) => {
  void fetchStatus(id)
}, { immediate: true })

function stateColor(state: ChannelConsentState): BadgeColor {
  switch (state) {
    case 'allowed':
      return 'success'
    case 'blocked_by_patient':
      return 'error'
    case 'unverified_consent':
      return 'warning'
    case 'missing_contact':
      return 'neutral'
  }
}

function stateLabel(state: ChannelConsentState): string {
  switch (state) {
    case 'allowed':
      return t('notifications.messages.consent.states.allowed')
    case 'blocked_by_patient':
      return t('notifications.messages.consent.states.blockedByPatient')
    case 'unverified_consent':
      return t('notifications.messages.consent.states.unverifiedConsent')
    case 'missing_contact':
      return t('notifications.messages.consent.states.missingContact')
  }
}

function channelLabel(channel: 'email' | 'whatsapp' | 'sms'): string {
  switch (channel) {
    case 'email':
      return t('notifications.messages.channels.email')
    case 'whatsapp':
      return t('notifications.messages.channels.whatsapp')
    case 'sms':
      return t('notifications.messages.channels.sms')
  }
}

function formatDate(iso: string | null): string | null {
  if (!iso) return null
  return new Date(iso).toLocaleDateString(intlLocale(locale.value), {
    dateStyle: 'medium'
  })
}
</script>

<template>
  <section
    v-if="canReadPrefs"
    :class="compact
      ? 'rounded-md border border-default bg-surface-muted p-3 space-y-2.5'
      : 'rounded-lg border border-default bg-surface p-4 space-y-3'"
    data-testid="patient-consent-status"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-sm font-semibold text-default">
        {{ t('notifications.messages.consent.title') }}
      </h3>
      <UButton
        v-if="canEditPrefs"
        :to="`/patients/${patientId}?tab=summary`"
        size="xs"
        color="neutral"
        variant="ghost"
        icon="i-lucide-sliders-horizontal"
        :label="t('notifications.messages.consent.editLink')"
      />
    </div>

    <USkeleton
      v-if="loading"
      class="h-12 w-full"
    />

    <p
      v-else-if="loadError"
      class="text-xs text-error"
    >
      {{ t('notifications.messages.consent.loadError') }}
    </p>

    <template v-else-if="statusData">
      <div
        v-if="statusData.do_not_contact"
        class="rounded-md border border-error/40 bg-error/5 px-3 py-2 text-xs text-error"
      >
        {{ t('notifications.messages.consent.doNotContact') }}
      </div>

      <div
        class="grid gap-2"
        :class="compact ? 'grid-cols-1' : 'grid-cols-1 sm:grid-cols-3'"
      >
        <div
          v-for="ch in statusData.channels"
          :key="ch.channel"
          class="flex items-start justify-between gap-2 rounded-md border border-default bg-surface px-3 py-2"
        >
          <div class="min-w-0">
            <div class="flex items-center gap-1.5 text-sm font-medium text-default">
              <UIcon
                :name="channelIcon(ch.channel)"
                class="h-4 w-4 shrink-0 text-muted"
              />
              <span>{{ channelLabel(ch.channel) }}</span>
            </div>
            <p
              v-if="ch.opt_in_at"
              class="mt-0.5 text-xs text-muted"
            >
              {{ t('notifications.messages.consent.optInAt', { date: formatDate(ch.opt_in_at) }) }}
            </p>
            <p
              v-if="!ch.channel_configured"
              class="mt-0.5 text-xs text-muted"
            >
              {{ t('notifications.messages.consent.notConfigured') }}
            </p>
          </div>
          <UBadge
            :color="stateColor(ch.status)"
            variant="soft"
            size="sm"
            class="shrink-0"
          >
            {{ stateLabel(ch.status) }}
          </UBadge>
        </div>
      </div>

      <div
        v-if="statusData.blocked_types.length > 0"
        class="flex flex-wrap items-center gap-1.5 text-xs text-muted"
      >
        <span>{{ t('notifications.messages.consent.blockedTypes') }}:</span>
        <UBadge
          v-for="ntype in statusData.blocked_types"
          :key="ntype"
          color="neutral"
          variant="subtle"
          size="xs"
        >
          {{ formatTemplateLabel(ntype, t, te) }}
        </UBadge>
      </div>
    </template>
  </section>
</template>
