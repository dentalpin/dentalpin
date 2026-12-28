<script setup lang="ts">
import EmailBranding from '../../components/settings/EmailBranding.vue'
import { PERMISSIONS } from '~~/app/config/permissions'
import type {
  NotificationChannel,
  NotificationTypeSettings,
  SmtpSettingsUpdate,
  SmtpTestRequest
} from '~~/app/types'

const { t } = useI18n()
const { currentClinic } = useClinicState()
const { can, isAdmin } = usePermissions()
const auth = useAuth()
const {
  settings,
  smtpSettings,
  isLoading,
  isSaving,
  isTesting,
  isSmtpLoading,
  isSmtpSaving,
  isSmtpTesting,
  notificationTypes,
  fetchSettings,
  updateSettings,
  testEmailConnection,
  fetchSmtpSettings,
  updateSmtpSettings,
  testSmtpConnection
} = useNotificationSettings()

// Local state for editing
const localSettings = ref<Record<string, NotificationTypeSettings>>({})
const hasChanges = ref(false)
// What the user typed into an "hours before" field while it isn't a valid
// value. It is kept out of localSettings, so a cleared field is never
// saved as 0; the field shows an error and Save stays disabled instead.
const hoursBeforeDraft = ref<Record<string, number | undefined>>({})

// Clinic-wide channel configuration (issue #287): which channel
// auto-sends use and which Send buttons the rest of the app renders.
const channelForm = reactive<{
  preferred_channel: NotificationChannel
  fallback_enabled: boolean
  manual_channels: string[]
  sms_daily_limit: number
  care_without_consent: boolean
}>({
  preferred_channel: 'email',
  fallback_enabled: true,
  manual_channels: ['email'],
  sms_daily_limit: 100,
  care_without_consent: false
})

const availableChannels = computed<readonly string[]>(() => settings.value?.available_channels ?? ['email'])
const whatsappAvailable = computed(() => availableChannels.value.includes('whatsapp'))
const smsAvailable = computed(() => availableChannels.value.includes('sms'))

const preferredOptions = computed(() => [
  { value: 'email', label: t('notifications.channels.email') },
  {
    value: 'whatsapp',
    label: t('notifications.channels.whatsapp'),
    disabled: !whatsappAvailable.value
  },
  {
    value: 'sms',
    label: t('notifications.channels.sms'),
    disabled: !smsAvailable.value
  }
])

// At least one manual channel is required (also enforced server-side).
const manualChannelsValid = computed(() => channelForm.manual_channels.length >= 1)

function toggleManualChannel(channel: string, checked: boolean) {
  const set = new Set(channelForm.manual_channels)
  if (checked) set.add(channel)
  else set.delete(channel)
  channelForm.manual_channels = [...set]
  onSettingChange()
}
const showTestEmailModal = ref(false)
const testEmail = ref('')

// SMTP Configuration state
const showSmtpModal = ref(false)
const smtpForm = ref<SmtpSettingsUpdate>({
  provider: 'disabled',
  host: '',
  port: 587,
  username: '',
  password: '',
  use_tls: true,
  use_ssl: false,
  from_email: '',
  from_name: ''
})
const smtpTestEmail = ref('')

// Provider options
const providerOptions = computed(() => [
  { value: 'smtp', label: 'SMTP' },
  { value: 'console', label: t('notifications.smtp.providers.console') },
  { value: 'disabled', label: t('notifications.smtp.providers.disabled') }
])

// Initialize local settings from fetched settings
watch(settings, (newSettings) => {
  if (newSettings?.settings) {
    localSettings.value = JSON.parse(JSON.stringify(newSettings.settings))
    hoursBeforeDraft.value = {}
    hasChanges.value = false
    const reminder = localSettings.value.appointment_reminder
    if (newSettings.open_days_status !== 'available' && reminder?.reminder_mode === 'open_days') {
      // Display the effective fallback. Only an explicit save persists it.
      reminder.reminder_mode = 'hours'
      hasChanges.value = true
    }
  }
  if (newSettings) {
    // A channel stored while it was connected stays stored after WhatsApp
    // or SMS is disconnected, and the PUT rejects it (422), so every save
    // failed (#1532). Load only channels that are available now; the Save
    // button then shows, because the form differs from what is stored.
    const available = newSettings.available_channels ?? ['email']
    const storedPreferred = newSettings.preferred_channel ?? 'email'
    const storedManual = newSettings.manual_channels ?? ['email']
    const preferred = available.includes(storedPreferred)
      ? storedPreferred
      : (available.includes('email') ? 'email' : (available[0] ?? 'email')) as NotificationChannel
    const manual = storedManual.filter(channel => available.includes(channel))
    channelForm.preferred_channel = preferred
    channelForm.fallback_enabled = newSettings.fallback_enabled ?? true
    channelForm.manual_channels = manual.length ? manual : [preferred]
    channelForm.sms_daily_limit = newSettings.sms_daily_limit ?? 100
    channelForm.care_without_consent = newSettings.care_without_consent ?? false
    if (preferred !== storedPreferred || manual.length !== storedManual.length) {
      hasChanges.value = true
    }
  }
}, { immediate: true })

// Initialize SMTP form from fetched settings
watch(smtpSettings, (newSettings) => {
  if (newSettings) {
    smtpForm.value = {
      provider: newSettings.provider,
      host: newSettings.host || '',
      port: newSettings.port || 587,
      username: newSettings.username || '',
      password: '', // Never populate password from server
      use_tls: newSettings.use_tls,
      use_ssl: newSettings.use_ssl,
      from_email: newSettings.from_email || '',
      from_name: newSettings.from_name || ''
    }
  }
}, { immediate: true })

// Fetch settings on mount
onMounted(() => {
  fetchSettings()
  fetchSmtpSettings()
  // Default test email to user's email
  if (auth.user.value?.email) {
    testEmail.value = auth.user.value.email
    smtpTestEmail.value = auth.user.value.email
  }
})

// Track changes
function onSettingChange() {
  hasChanges.value = true
}

// Per-type settings edited on this page (channels are not, yet).
type ScalarSetting = 'enabled' | 'auto_send' | 'hours_before' | 'reminder_mode' | 'open_days_before' | 'send_at' | 'recall_mode' | 'days_before'
type ScalarSettings = Required<Pick<NotificationTypeSettings, ScalarSetting>>

// Settings for a notification type, with defaults for anything unset
function settingsFor(key: string): ScalarSettings {
  const setting = localSettings.value[key]
  return {
    enabled: setting?.enabled ?? true,
    auto_send: setting?.auto_send ?? true,
    hours_before: setting?.hours_before ?? 24,
    recall_mode: setting?.recall_mode ?? 'created',
    days_before: setting?.days_before ?? 14,
    reminder_mode: setting?.reminder_mode ?? 'hours',
    open_days_before: setting?.open_days_before ?? 1,
    send_at: setting?.send_at ?? '10:00'
  }
}

// Update local setting
function updateLocalSetting<K extends ScalarSetting>(key: string, field: K, value: ScalarSettings[K]) {
  const setting = localSettings.value[key] ?? (localSettings.value[key] = { auto_send: true, enabled: true })
  setting[field] = value
  onSettingChange()
}

// Keep the default lead time next to creation, then list the other days in order.
const recallOptions = computed(() => {
  const days = Array.from({ length: 60 }, (_, i) => ({
    value: i + 1,
    label: t('notifications.recallDaysBefore', i + 1)
  }))
  return [
    [{ value: 0, label: t('notifications.recallOnCreation') }, days[13]!],
    days.filter(day => day.value !== 14)
  ]
})

function setRecallTiming(days: number) {
  updateLocalSetting('recall_reminder', 'recall_mode', days ? 'before_due' : 'created')
  if (days) updateLocalSetting('recall_reminder', 'days_before', days)
}

// Reminder lead time, in whole hours. The API rejects anything else (#1243).
const HOURS_BEFORE_MIN = 1
const HOURS_BEFORE_MAX = 168

function isValidHoursBefore(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value)
    && value >= HOURS_BEFORE_MIN && value <= HOURS_BEFORE_MAX
}

function hoursBeforeInput(key: string): number | undefined {
  return key in hoursBeforeDraft.value ? hoursBeforeDraft.value[key] : settingsFor(key).hours_before
}

function hoursBeforeInvalid(key: string): boolean {
  return key in hoursBeforeDraft.value || !isValidHoursBefore(settingsFor(key).hours_before)
}

function onHoursBeforeInput(key: string, value: string | number) {
  const hours = value === '' || value == null ? undefined : Number(value)
  if (isValidHoursBefore(hours)) {
    hoursBeforeDraft.value = Object.fromEntries(
      Object.entries(hoursBeforeDraft.value).filter(([draftKey]) => draftKey !== key)
    )
    updateLocalSetting(key, 'hours_before', hours)
  } else {
    hoursBeforeDraft.value = { ...hoursBeforeDraft.value, [key]: hours }
    onSettingChange()
  }
}

// Half-hour steps; a stored time that is not on the grid stays selectable.
const SEND_AT_STEPS = Array.from({ length: 48 }, (_, i) =>
  `${String(Math.floor(i / 2)).padStart(2, '0')}:${i % 2 ? '30' : '00'}`)

function sendAtItems(current: string): string[] {
  return SEND_AT_STEPS.includes(current) ? SEND_AT_STEPS : [...SEND_AT_STEPS, current].sort()
}

const isOpenDays = (key: string) => settingsFor(key).reminder_mode === 'open_days'

// The number in the sentence: days in open-days mode, hours otherwise.
function leadValue(key: string) {
  return isOpenDays(key) ? settingsFor(key).open_days_before : hoursBeforeInput(key)
}

function leadCount(key: string): number {
  const n = Number(leadValue(key))
  return Number.isFinite(n) ? n : 1
}

function onLeadInput(key: string, value: string | number) {
  if (isOpenDays(key)) updateLocalSetting(key, 'open_days_before', Number(value))
  else onHoursBeforeInput(key, value)
}

function leadInvalid(key: string): boolean {
  return isOpenDays(key) ? calendarInvalid(key) : hoursBeforeInvalid(key)
}

// The fallback hours are tucked away in open-days mode. They show again if
// the stored value cannot be saved, so nobody is stuck behind a hidden field.
const fallbackOpen = ref<Record<string, boolean>>({})
const fallbackShown = (key: string) => fallbackOpen.value[key] === true || hoursBeforeInvalid(key)

function calendarInvalid(key: string) {
  const { open_days_before: days, send_at: at } = settingsFor(key)
  return !Number.isInteger(days) || days < 1 || days > 30 || !/^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(at)
}

const hoursBeforeValid = computed(() =>
  notificationTypes.value
    .filter(type => type.supportsHoursBefore)
    .every(type => !hoursBeforeInvalid(type.key) && !calendarInvalid(type.key))
)

// Save all settings
async function saveSettings() {
  if (!manualChannelsValid.value || !hoursBeforeValid.value) return
  const payload: Record<string, NotificationTypeSettings> = JSON.parse(JSON.stringify(localSettings.value))
  // A row saved before the API validated it can hold hours_before: null.
  // The field shows the default for it, so save what is shown.
  for (const type of notificationTypes.value) {
    const setting = payload[type.key]
    if (type.supportsHoursBefore && setting && setting.hours_before == null) {
      setting.hours_before = settingsFor(type.key).hours_before
    }
  }
  const success = await updateSettings({
    preferred_channel: channelForm.preferred_channel,
    fallback_enabled: channelForm.fallback_enabled,
    manual_channels: channelForm.manual_channels,
    sms_daily_limit: channelForm.sms_daily_limit,
    care_without_consent: channelForm.care_without_consent,
    settings: payload
  })
  if (success) {
    hasChanges.value = false
  }
}

// Test email connection
async function handleTestEmail() {
  if (!testEmail.value) return
  await testEmailConnection(testEmail.value)
  showTestEmailModal.value = false
}

// Open SMTP configuration modal
function openSmtpModal() {
  // Reset form with current values
  if (smtpSettings.value) {
    smtpForm.value = {
      provider: smtpSettings.value.provider,
      host: smtpSettings.value.host || '',
      port: smtpSettings.value.port || 587,
      username: smtpSettings.value.username || '',
      password: '',
      use_tls: smtpSettings.value.use_tls,
      use_ssl: smtpSettings.value.use_ssl,
      from_email: smtpSettings.value.from_email || '',
      from_name: smtpSettings.value.from_name || ''
    }
  }
  showSmtpModal.value = true
}

// Test SMTP connection
async function handleSmtpTest() {
  if (!smtpForm.value.host || !smtpForm.value.from_email || !smtpTestEmail.value) return

  const request: SmtpTestRequest = {
    host: smtpForm.value.host,
    port: smtpForm.value.port || 587,
    username: smtpForm.value.username,
    password: smtpForm.value.password,
    use_tls: smtpForm.value.use_tls ?? true,
    use_ssl: smtpForm.value.use_ssl ?? false,
    from_email: smtpForm.value.from_email,
    to_email: smtpTestEmail.value
  }

  await testSmtpConnection(request)
}

// Save SMTP settings
async function handleSmtpSave() {
  const dataToSave: SmtpSettingsUpdate = {
    provider: smtpForm.value.provider,
    host: smtpForm.value.host,
    port: smtpForm.value.port,
    username: smtpForm.value.username,
    use_tls: smtpForm.value.use_tls,
    use_ssl: smtpForm.value.use_ssl,
    from_email: smtpForm.value.from_email,
    from_name: smtpForm.value.from_name
  }

  // Only include password if it was entered
  if (smtpForm.value.password) {
    dataToSave.password = smtpForm.value.password
  }

  const success = await updateSmtpSettings(dataToSave)
  if (success) {
    showSmtpModal.value = false
  }
}

// Get status color for SMTP
const smtpStatusColor = computed(() => {
  if (!smtpSettings.value) return 'bg-[var(--color-text-subtle)]'
  if (smtpSettings.value.provider === 'disabled') return 'bg-[var(--color-text-subtle)]'
  if (smtpSettings.value.is_verified) return 'bg-[var(--color-success-accent)]'
  if (smtpSettings.value.host) return 'bg-[var(--color-warning-accent)]'
  return 'bg-[var(--color-text-subtle)]'
})

// Get status text for SMTP
const smtpStatusText = computed(() => {
  if (!smtpSettings.value) return t('notifications.smtp.status.not_configured')
  if (smtpSettings.value.provider === 'disabled') return t('notifications.smtp.status.disabled')
  if (smtpSettings.value.provider === 'console') return t('notifications.smtp.status.console')
  if (smtpSettings.value.is_verified) return t('notifications.smtp.status.verified')
  if (smtpSettings.value.host) return t('notifications.smtp.status.not_verified')
  return t('notifications.smtp.status.not_configured')
})

// Redirect non-admins
if (!isAdmin.value) {
  navigateTo('/settings')
}
</script>

<template>
  <div class="space-y-6">
    <!-- Page header -->
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div>
        <SettingsBackLink
          to="/settings/communications"
          :label="t('settings.categories.communications.label')"
        />
        <h1 class="text-display text-default">
          {{ t('notifications.title') }}
        </h1>
        <p class="text-muted">
          {{ t('notifications.pageDescription') }}
        </p>
      </div>

      <div class="flex flex-wrap gap-2">
        <UButton
          v-if="can(PERMISSIONS.notifications.templatesRead)"
          to="/settings/communications/templates"
          variant="outline"
          icon="i-lucide-file-pen-line"
        >
          {{ t('notifications.templateEditor.title') }}
        </UButton>
        <UButton
          variant="outline"
          icon="i-lucide-mail-check"
          :loading="isTesting"
          @click="showTestEmailModal = true"
        >
          {{ t('notifications.testConnection') }}
        </UButton>
        <UButton
          v-if="hasChanges"
          icon="i-lucide-save"
          :loading="isSaving"
          :disabled="!manualChannelsValid || !hoursBeforeValid"
          @click="saveSettings"
        >
          {{ t('common.save') }}
        </UButton>
      </div>
    </div>

    <!-- Loading state -->
    <div
      v-if="isLoading"
      class="space-y-4"
    >
      <USkeleton class="h-32 w-full" />
      <USkeleton class="h-64 w-full" />
    </div>

    <!-- Settings content -->
    <template v-else>
      <!-- Clinic channels (issue #287) -->
      <UCard>
        <template #header>
          <div class="flex items-center gap-2">
            <UIcon
              name="i-lucide-send"
              class="w-5 h-5 text-primary-accent"
            />
            <h2 class="font-semibold text-default">
              {{ t('notifications.channels.cardTitle') }}
            </h2>
          </div>
        </template>

        <p class="text-caption text-subtle mb-6">
          {{ t('notifications.channels.cardDescription') }}
        </p>

        <div class="space-y-6">
          <!-- Preferred channel -->
          <UFormField
            :label="t('notifications.channels.preferredLabel')"
            :help="t('notifications.channels.preferredHelp')"
          >
            <USelect
              v-model="channelForm.preferred_channel"
              :items="preferredOptions"
              value-key="value"
              label-key="label"
              class="w-full sm:w-64"
              @update:model-value="onSettingChange"
            />
          </UFormField>

          <!-- Fallback -->
          <div class="flex items-start gap-3">
            <USwitch
              v-model="channelForm.fallback_enabled"
              @update:model-value="onSettingChange"
            />
            <div>
              <p class="text-sm font-medium text-default">
                {{ t('notifications.channels.fallbackLabel') }}
              </p>
              <p class="text-caption text-subtle">
                {{ t('notifications.channels.fallbackHelp') }}
              </p>
            </div>
          </div>

          <USwitch
            :model-value="localSettings.appointment_calendar?.enabled === true"
            :label="t('notifications.appointmentCalendar')"
            :description="t('notifications.appointmentCalendarHelp')"
            @update:model-value="updateLocalSetting('appointment_calendar', 'enabled', $event)"
          />

          <USwitch
            :model-value="localSettings.budget_public_link?.enabled !== false"
            :label="t('notifications.budgetPublicLink')"
            :description="t('notifications.budgetPublicLinkHelp')"
            :disabled="!can(PERMISSIONS.notifications.settingsWrite)"
            data-testid="budget-public-link-switch"
            @update:model-value="updateLocalSetting('budget_public_link', 'enabled', $event)"
          />

          <!-- SMS daily budget -->
          <UFormField
            :label="t('notifications.channels.smsDailyLimitLabel')"
            :help="t('notifications.channels.smsDailyLimitHelp')"
          >
            <UInput
              v-model="channelForm.sms_daily_limit"
              type="number"
              min="0"
              step="1"
              class="w-full sm:w-64"
              @update:model-value="onSettingChange"
            />
          </UFormField>

          <!-- Manual send buttons -->
          <div>
            <p class="text-sm font-medium text-default mb-1">
              {{ t('notifications.channels.manualLabel') }}
            </p>
            <p class="text-caption text-subtle mb-3">
              {{ t('notifications.channels.manualHelp') }}
            </p>
            <div class="flex flex-col gap-2">
              <UCheckbox
                :model-value="channelForm.manual_channels.includes('email')"
                :label="t('notifications.channels.email')"
                @update:model-value="(v: boolean | 'indeterminate') => toggleManualChannel('email', v === true)"
              />
              <UCheckbox
                :model-value="channelForm.manual_channels.includes('whatsapp')"
                :label="t('notifications.channels.whatsapp')"
                :disabled="!whatsappAvailable"
                @update:model-value="(v: boolean | 'indeterminate') => toggleManualChannel('whatsapp', v === true)"
              />
              <UCheckbox
                :model-value="channelForm.manual_channels.includes('sms')"
                :label="t('notifications.channels.sms')"
                :disabled="!smsAvailable"
                @update:model-value="(v: boolean | 'indeterminate') => toggleManualChannel('sms', v === true)"
              />
            </div>
            <p
              v-if="!manualChannelsValid"
              class="text-caption text-danger-accent mt-2"
            >
              {{ t('notifications.channels.manualAtLeastOne') }}
            </p>
          </div>

          <USwitch
            v-model="channelForm.care_without_consent"
            :label="t('notifications.careWithoutConsent.label')"
            :description="t('notifications.careWithoutConsent.help')"
            class="pt-4 border-t border-subtle"
            data-testid="care-without-consent-switch"
            @update:model-value="onSettingChange"
          />

          <!-- WhatsApp not connected hint -->
          <div
            v-if="!whatsappAvailable"
            class="p-3 alert-surface-info rounded-lg flex items-start gap-2"
          >
            <UIcon
              name="i-lucide-message-circle"
              class="w-4 h-4 text-info-accent flex-shrink-0 mt-0.5"
            />
            <p class="text-caption text-info">
              {{ t('notifications.channels.whatsappUnavailableHint') }}
              <NuxtLink
                to="/settings/integrations/whatsapp-kapso"
                class="underline font-medium"
              >
                {{ t('notifications.channels.whatsappConnect') }}
              </NuxtLink>
            </p>
          </div>

          <!-- SMS provider not configured hint -->
          <div
            v-if="!smsAvailable"
            class="p-3 alert-surface-info rounded-lg flex items-start gap-2"
          >
            <UIcon
              name="i-lucide-message-square-text"
              class="w-4 h-4 text-info-accent flex-shrink-0 mt-0.5"
            />
            <p class="text-caption text-info">
              {{ t('notifications.channels.smsUnavailableHint') }}
              <NuxtLink
                to="/settings/integrations/sms-gateway"
                class="underline font-medium"
              >
                {{ t('notifications.channels.smsConnect') }}
              </NuxtLink>
            </p>
          </div>
        </div>
      </UCard>

      <!-- Notification Types Configuration -->
      <UCard>
        <template #header>
          <div class="flex items-center gap-2">
            <UIcon
              name="i-lucide-bell"
              class="w-5 h-5 text-primary-accent"
            />
            <h2 class="font-semibold text-default">
              {{ t('notifications.autoVsManual') }}
            </h2>
          </div>
        </template>

        <p class="text-caption text-subtle mb-6">
          {{ t('notifications.autoVsManualDescription') }}
        </p>

        <div class="overflow-x-auto">
          <table class="w-full max-md:block">
            <thead class="max-md:sr-only">
              <tr class="border-b border-default">
                <th class="text-start py-3 px-4 font-medium text-muted dark:text-subtle">
                  {{ t('notifications.notificationType') }}
                </th>
                <th class="text-center py-3 px-4 font-medium text-muted dark:text-subtle w-24">
                  {{ t('notifications.enabled') }}
                </th>
                <th class="text-center py-3 px-4 font-medium text-muted dark:text-subtle w-32">
                  {{ t('notifications.autoSend') }}
                </th>
                <th class="text-center py-3 px-4 font-medium text-muted dark:text-subtle w-32">
                  {{ t('notifications.options') }}
                </th>
              </tr>
            </thead>
            <tbody class="max-md:block">
              <tr
                v-for="type in notificationTypes"
                :key="type.key"
                class="border-b border-subtle max-md:grid max-md:grid-cols-2 max-md:gap-3 max-md:py-4"
              >
                <td class="py-4 px-4 max-md:col-span-2 max-md:p-0">
                  <div>
                    <p class="font-medium text-default">
                      {{ type.label }}
                    </p>
                    <p class="text-caption text-subtle">
                      {{ type.description }}
                    </p>
                  </div>
                </td>
                <td class="py-4 px-4 text-center max-md:flex max-md:items-center max-md:gap-2 max-md:p-0">
                  <span class="text-caption text-subtle md:hidden">{{ t('notifications.enabled') }}</span>
                  <USwitch
                    :aria-label="t('notifications.enabled')"
                    :model-value="settingsFor(type.key).enabled"
                    @update:model-value="(v: boolean) => updateLocalSetting(type.key, 'enabled', v)"
                  />
                </td>
                <td class="py-4 px-4 text-center max-md:flex max-md:items-center max-md:gap-2 max-md:p-0">
                  <span class="text-caption text-subtle md:hidden">{{ t('notifications.autoSend') }}</span>
                  <USwitch
                    :aria-label="t('notifications.autoSend')"
                    :model-value="settingsFor(type.key).auto_send"
                    :disabled="!settingsFor(type.key).enabled"
                    @update:model-value="(v: boolean) => updateLocalSetting(type.key, 'auto_send', v)"
                  />
                </td>
                <td class="py-4 px-4 text-center max-md:col-span-2 max-md:overflow-x-auto max-md:p-0">
                  <div
                    v-if="type.supportsHoursBefore"
                    class="flex flex-col items-center gap-1"
                  >
                    <p
                      v-if="settings?.open_days_status && settings.open_days_status !== 'available'"
                      role="status"
                      class="text-caption text-warning"
                    >
                      {{ t(settings.open_days_status === 'no_weekly_hours' ? 'notifications.missingHours' : 'notifications.missingSchedules') }}
                    </p>
                    <!-- One sentence: "Send [1] [open day before] at [10:00]". -->
                    <div class="flex items-center justify-center gap-2 whitespace-nowrap max-md:justify-start max-md:flex-wrap">
                      <span class="text-caption text-subtle">{{ t('notifications.sendPrefix') }}</span>
                      <!-- Left editable while invalid even if the type is off: the API rejects the value either way. -->
                      <UInput
                        :model-value="leadValue(type.key)"
                        type="number"
                        :min="isOpenDays(type.key) ? 1 : HOURS_BEFORE_MIN"
                        :max="isOpenDays(type.key) ? 30 : HOURS_BEFORE_MAX"
                        step="1"
                        class="w-16"
                        :aria-label="t('notifications.reminderMode')"
                        :color="leadInvalid(type.key) ? 'error' : undefined"
                        :highlight="leadInvalid(type.key)"
                        :aria-invalid="leadInvalid(type.key)"
                        :disabled="!settingsFor(type.key).enabled && !leadInvalid(type.key)"
                        @update:model-value="(v: string | number) => onLeadInput(type.key, v)"
                      />
                      <USelect
                        v-if="settings?.open_days_status === 'available'"
                        :aria-label="t('notifications.reminderMode')"
                        :items="[
                          { label: t('notifications.byHours', leadCount(type.key)), value: 'hours' },
                          { label: t('notifications.byOpenDays', leadCount(type.key)), value: 'open_days' }
                        ]"
                        :model-value="settingsFor(type.key).reminder_mode"
                        :disabled="hoursBeforeInvalid(type.key) || calendarInvalid(type.key)"
                        class="min-w-44"
                        @update:model-value="v => updateLocalSetting(type.key, 'reminder_mode', v === 'open_days' ? v : 'hours')"
                      />
                      <span
                        v-else
                        class="text-caption text-subtle"
                      >{{ t('notifications.byHours', leadCount(type.key)) }}</span>
                      <template v-if="isOpenDays(type.key)">
                        <span class="text-caption text-subtle">{{ t('notifications.atClinicTime') }}</span>
                        <!-- A list, not a native time field: always 24 h, whatever the browser language. -->
                        <USelect
                          :items="sendAtItems(settingsFor(type.key).send_at)"
                          class="w-24"
                          :aria-label="t('notifications.atClinicTimeLabel')"
                          :model-value="settingsFor(type.key).send_at"
                          @update:model-value="v => updateLocalSetting(type.key, 'send_at', String(v))"
                        />
                      </template>
                    </div>
                    <p
                      v-if="isOpenDays(type.key) && calendarInvalid(type.key)"
                      class="text-caption text-danger-accent"
                    >
                      {{ t('notifications.calendarRange') }}
                    </p>
                    <!-- Hours stay the fallback when the calendar goes away: tucked
                         away, but opened by itself if a stored value needs fixing. -->
                    <template v-if="isOpenDays(type.key)">
                      <p class="max-w-sm text-caption text-muted">
                        {{ t('notifications.openDaysHint') }}
                      </p>
                      <UButton
                        v-if="!fallbackShown(type.key)"
                        size="xs"
                        variant="link"
                        color="neutral"
                        @click="fallbackOpen = { ...fallbackOpen, [type.key]: true }"
                      >
                        {{ t('notifications.fallbackToggle', { hours: settingsFor(type.key).hours_before }) }}
                      </UButton>
                      <div
                        v-else
                        class="flex items-center justify-center gap-2 whitespace-nowrap max-md:justify-start max-md:flex-wrap"
                      >
                        <span class="text-caption text-subtle">{{ t('notifications.fallbackIntro') }}</span>
                        <UInput
                          :model-value="hoursBeforeInput(type.key)"
                          type="number"
                          :min="HOURS_BEFORE_MIN"
                          :max="HOURS_BEFORE_MAX"
                          step="1"
                          class="w-16"
                          :aria-label="t('notifications.fallbackIntro')"
                          :color="hoursBeforeInvalid(type.key) ? 'error' : undefined"
                          :highlight="hoursBeforeInvalid(type.key)"
                          :aria-invalid="hoursBeforeInvalid(type.key)"
                          @update:model-value="(v: string | number) => onHoursBeforeInput(type.key, v)"
                        />
                        <span class="text-caption text-subtle">{{ t('notifications.hoursBefore') }}</span>
                      </div>
                    </template>
                    <p
                      v-if="hoursBeforeInvalid(type.key)"
                      class="text-caption text-danger-accent"
                    >
                      {{ t('notifications.hoursBeforeRange') }}
                    </p>
                  </div>
                  <USelect
                    v-else-if="type.key === 'recall_reminder'"
                    :aria-label="type.label"
                    :items="recallOptions"
                    :model-value="settingsFor(type.key).recall_mode === 'before_due' ? settingsFor(type.key).days_before : 0"
                    :disabled="!settingsFor(type.key).enabled || !settingsFor(type.key).auto_send"
                    class="w-full min-w-48"
                    @update:model-value="setRecallTiming"
                  />
                  <span
                    v-else
                    class="text-subtle"
                  >-</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="mt-6 p-4 alert-surface-info rounded-lg">
          <div class="flex gap-3">
            <UIcon
              name="i-lucide-info"
              class="w-5 h-5 text-info-accent flex-shrink-0 mt-0.5"
            />
            <div class="text-sm text-info">
              <p class="font-medium mb-1">
                {{ t('notifications.infoTitle') }}
              </p>
              <ul class="list-disc list-inside space-y-1">
                <li>{{ t('notifications.infoAutoSend') }}</li>
                <li>{{ t('notifications.infoManualSend') }}</li>
                <li>{{ t('notifications.infoDisabled') }}</li>
              </ul>
            </div>
          </div>
        </div>
      </UCard>

      <EmailBranding
        v-if="can(PERMISSIONS.notifications.settingsWrite)"
        :key="currentClinic?.id"
        :clinic-id="currentClinic?.id"
      />

      <!-- SMTP Configuration -->
      <UCard>
        <template #header>
          <div class="flex items-center justify-between">
            <div class="flex items-center gap-2">
              <UIcon
                name="i-lucide-server"
                class="w-5 h-5 text-primary-accent"
              />
              <h2 class="font-semibold text-default">
                {{ t('notifications.smtp.title') }}
              </h2>
            </div>
            <UButton
              variant="outline"
              size="sm"
              icon="i-lucide-settings"
              :loading="isSmtpLoading"
              @click="openSmtpModal"
            >
              {{ t('notifications.smtp.configure') }}
            </UButton>
          </div>
        </template>

        <div
          v-if="isSmtpLoading"
          class="space-y-3"
        >
          <USkeleton class="h-6 w-48" />
          <USkeleton class="h-4 w-64" />
        </div>

        <div
          v-else
          class="space-y-4"
        >
          <!-- Status indicator -->
          <div class="flex items-center gap-3">
            <div
              class="w-3 h-3 rounded-full"
              :class="smtpStatusColor"
            />
            <span class="text-muted">
              {{ smtpStatusText }}
            </span>
            <UBadge
              v-if="smtpSettings?.is_verified && smtpSettings?.last_verified_at"
              color="neutral"
              variant="subtle"
              size="xs"
            >
              {{ new Date(smtpSettings.last_verified_at).toLocaleDateString() }}
            </UBadge>
          </div>

          <!-- SMTP details if configured -->
          <div
            v-if="smtpSettings?.host && smtpSettings.provider === 'smtp'"
            class="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm"
          >
            <div>
              <span class="text-muted">{{ t('notifications.smtp.host') }}:</span>
              <span class="ms-2 text-default">{{ smtpSettings.host }}:{{ smtpSettings.port }}</span>
            </div>
            <div>
              <span class="text-muted">{{ t('notifications.smtp.fromEmail') }}:</span>
              <span class="ms-2 text-default">{{ smtpSettings.from_email || '-' }}</span>
            </div>
            <div>
              <span class="text-muted">{{ t('notifications.smtp.security') }}:</span>
              <span class="ms-2 text-default">
                {{ smtpSettings.use_ssl ? 'SSL' : smtpSettings.use_tls ? 'TLS' : 'None' }}
              </span>
            </div>
            <div>
              <span class="text-muted">{{ t('notifications.smtp.username') }}:</span>
              <span class="ms-2 text-default">{{ smtpSettings.username || '-' }}</span>
            </div>
          </div>

          <!-- Info message -->
          <p class="text-caption text-subtle">
            {{ t('notifications.smtp.description') }}
          </p>
        </div>
      </UCard>
    </template>

    <!-- Test Email Modal -->
    <UModal v-model:open="showTestEmailModal">
      <template #content>
        <UCard>
          <template #header>
            <div class="flex items-center gap-2">
              <UIcon
                name="i-lucide-mail-check"
                class="w-5 h-5 text-primary-accent"
              />
              <h3 class="font-semibold text-default">
                {{ t('notifications.testEmailTitle') }}
              </h3>
            </div>
          </template>

          <form
            class="space-y-4"
            @submit.prevent="handleTestEmail"
          >
            <p class="text-caption text-subtle">
              {{ t('notifications.testEmailDescription') }}
            </p>

            <UFormField :label="t('common.email')">
              <UInput
                v-model="testEmail"
                type="email"
                required
              />
            </UFormField>

            <div class="flex justify-end gap-2 pt-4">
              <UButton
                variant="ghost"
                @click="showTestEmailModal = false"
              >
                {{ t('common.cancel') }}
              </UButton>
              <UButton
                type="submit"
                :loading="isTesting"
              >
                {{ t('notifications.sendTestEmail') }}
              </UButton>
            </div>
          </form>
        </UCard>
      </template>
    </UModal>

    <!-- SMTP Configuration Modal -->
    <UModal
      v-model:open="showSmtpModal"
      :ui="{ content: 'max-w-2xl' }"
    >
      <template #content>
        <UCard>
          <template #header>
            <div class="flex items-center gap-2">
              <UIcon
                name="i-lucide-server"
                class="w-5 h-5 text-primary-accent"
              />
              <h3 class="font-semibold text-default">
                {{ t('notifications.smtp.title') }}
              </h3>
            </div>
          </template>

          <form
            method="post"
            class="space-y-6"
            @submit.prevent="handleSmtpSave"
          >
            <!-- Provider selection -->
            <UFormField :label="t('notifications.smtp.provider')">
              <USelect
                v-model="smtpForm.provider"
                :items="providerOptions"
                value-key="value"
                label-key="label"
              />
            </UFormField>

            <!-- SMTP Configuration (only shown when provider is smtp) -->
            <template v-if="smtpForm.provider === 'smtp'">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <UFormField :label="t('notifications.smtp.host')">
                  <UInput
                    v-model="smtpForm.host"
                    placeholder="smtp.example.com"
                    required
                  />
                </UFormField>

                <UFormField :label="t('notifications.smtp.port')">
                  <UInput
                    v-model.number="smtpForm.port"
                    type="number"
                    min="1"
                    max="65535"
                    required
                  />
                </UFormField>
              </div>

              <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <UFormField :label="t('notifications.smtp.username')">
                  <UInput
                    v-model="smtpForm.username"
                    placeholder="user@example.com"
                  />
                </UFormField>

                <UFormField :label="t('notifications.smtp.password')">
                  <UInput
                    v-model="smtpForm.password"
                    type="password"
                    :placeholder="smtpSettings?.has_password ? '••••••••' : ''"
                  />
                  <p
                    v-if="smtpSettings?.has_password"
                    class="text-caption text-subtle mt-1"
                  >
                    {{ t('notifications.smtp.passwordHint') }}
                  </p>
                </UFormField>
              </div>

              <div class="flex gap-6">
                <UFormField>
                  <div class="flex items-center gap-2">
                    <USwitch v-model="smtpForm.use_tls" />
                    <span class="text-sm text-muted">{{ t('notifications.smtp.useTls') }}</span>
                  </div>
                </UFormField>

                <UFormField>
                  <div class="flex items-center gap-2">
                    <USwitch v-model="smtpForm.use_ssl" />
                    <span class="text-sm text-muted">{{ t('notifications.smtp.useSsl') }}</span>
                  </div>
                </UFormField>
              </div>

              <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <UFormField :label="t('notifications.smtp.fromEmail')">
                  <UInput
                    v-model="smtpForm.from_email"
                    type="email"
                    placeholder="noreply@clinic.com"
                    required
                  />
                </UFormField>

                <UFormField :label="t('notifications.smtp.fromName')">
                  <UInput
                    v-model="smtpForm.from_name"
                    :placeholder="t('notifications.smtp.fromNamePlaceholder')"
                  />
                </UFormField>
              </div>

              <!-- Test connection section -->
              <div class="p-4 bg-surface-muted rounded-lg space-y-3">
                <p class="text-sm font-medium text-muted">
                  {{ t('notifications.smtp.testConnectionTitle') }}
                </p>
                <div class="flex gap-3">
                  <UInput
                    v-model="smtpTestEmail"
                    type="email"
                    :placeholder="t('notifications.smtp.testEmailPlaceholder')"
                    class="flex-1"
                  />
                  <UButton
                    type="button"
                    variant="outline"
                    :loading="isSmtpTesting"
                    :disabled="!smtpForm.host || !smtpForm.from_email || !smtpTestEmail"
                    @click="handleSmtpTest"
                  >
                    {{ t('notifications.smtp.testConnection') }}
                  </UButton>
                </div>
              </div>
            </template>

            <!-- Console mode info -->
            <div
              v-else-if="smtpForm.provider === 'console'"
              class="p-4 alert-surface-info rounded-lg"
            >
              <p class="text-sm text-info">
                {{ t('notifications.smtp.consoleNote') }}
              </p>
            </div>

            <!-- Disabled mode info -->
            <div
              v-else-if="smtpForm.provider === 'disabled'"
              class="p-4 alert-surface-warning rounded-lg"
            >
              <p class="text-sm text-yellow-700">
                {{ t('notifications.smtp.disabledNote') }}
              </p>
            </div>

            <div class="flex justify-end gap-2 pt-4 border-t border-default">
              <UButton
                type="button"
                variant="ghost"
                @click="showSmtpModal = false"
              >
                {{ t('common.cancel') }}
              </UButton>
              <UButton
                type="submit"
                :loading="isSmtpSaving"
              >
                {{ t('common.save') }}
              </UButton>
            </div>
          </form>
        </UCard>
      </template>
    </UModal>
  </div>
</template>
