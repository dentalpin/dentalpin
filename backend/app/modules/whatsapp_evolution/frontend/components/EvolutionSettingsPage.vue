<script setup lang="ts">
import { useWhatsappEvolution } from '../composables/useWhatsappEvolution'
import { errorDetail } from '~~/app/utils/error'

const { t } = useI18n()
const toast = useToast()
const { settings, loading, fetchSettings, connect, disconnect, sendTest } = useWhatsappEvolution()

const qr = ref<string | null>(null)
const connecting = ref(false)
const disconnecting = ref(false)
const confirmDisconnect = ref(false)
const testNumber = ref('')
const testing = ref(false)
let poll: ReturnType<typeof setInterval> | null = null
let refreshQr: ReturnType<typeof setInterval> | null = null
let stopAt = 0

const connected = computed(() => settings.value?.state === 'open')

function stopPolling() {
  if (poll) clearInterval(poll)
  if (refreshQr) clearInterval(refreshQr)
  poll = null
  refreshQr = null
}

onMounted(() => fetchSettings())
onBeforeUnmount(stopPolling)

async function startConnect() {
  connecting.value = true
  try {
    const res = await connect()
    if (res.state === 'open') {
      qr.value = null
      await fetchSettings(true)
      toast.add({ title: t('whatsapp_evolution.connectedToast'), color: 'success' })
      return
    }
    qr.value = res.qr
    stopPolling()
    stopAt = Date.now() + 3 * 60 * 1000
    poll = setInterval(async () => {
      await fetchSettings(true)
      if (settings.value?.state === 'open') {
        stopPolling()
        qr.value = null
        toast.add({ title: t('whatsapp_evolution.connectedToast'), color: 'success' })
      } else if (Date.now() > stopAt) {
        stopPolling()
        qr.value = null
      }
    }, 3000)
    refreshQr = setInterval(async () => {
      try {
        const again = await connect()
        if (again.qr) qr.value = again.qr
      } catch { /* the next poll shows the state */ }
    }, 40000)
  } catch (e) {
    toast.add({ title: t('whatsapp_evolution.connectError'), description: errorDetail(e), color: 'error' })
  } finally {
    connecting.value = false
  }
}

async function onDisconnect() {
  disconnecting.value = true
  try {
    await disconnect()
    confirmDisconnect.value = false
    toast.add({ title: t('whatsapp_evolution.disconnectedToast'), color: 'success' })
  } catch (e) {
    toast.add({ title: t('whatsapp_evolution.connectError'), description: errorDetail(e), color: 'error' })
  } finally {
    disconnecting.value = false
  }
}

async function onTest() {
  if (!testNumber.value) return
  testing.value = true
  try {
    const res = await sendTest(testNumber.value)
    if (res.success) toast.add({ title: t('whatsapp_evolution.testOk'), color: 'success' })
    else toast.add({ title: t('whatsapp_evolution.testFail'), description: res.error ?? '', color: 'error' })
  } catch (e) {
    toast.add({ title: t('whatsapp_evolution.testFail'), description: errorDetail(e), color: 'error' })
  } finally {
    testing.value = false
  }
}
</script>

<template>
  <div class="space-y-6 max-w-2xl">
    <div>
      <h2 class="text-lg font-semibold">
        {{ t('whatsapp_evolution.settings.title') }}
      </h2>
      <p class="text-sm text-gray-500">
        {{ t('whatsapp_evolution.settings.description') }}
      </p>
    </div>

    <USkeleton
      v-if="loading && !settings"
      class="h-40 w-full"
    />

    <template v-else>
      <UAlert
        v-if="settings && !settings.server_configured"
        color="warning"
        variant="subtle"
        icon="i-lucide-triangle-alert"
        :title="t('whatsapp_evolution.notConfigured')"
      />

      <UAlert
        color="warning"
        variant="subtle"
        icon="i-lucide-shield-alert"
        :title="t('whatsapp_evolution.riskTitle')"
        :description="t('whatsapp_evolution.riskText')"
      />

      <UCard>
        <template #header>
          <div class="flex items-center justify-between gap-3">
            <span class="font-medium">{{ t('whatsapp_evolution.connection') }}</span>
            <UBadge
              :color="connected ? 'success' : 'neutral'"
              variant="subtle"
              :icon="connected ? 'i-lucide-circle-check' : 'i-lucide-circle-dashed'"
            >
              {{ connected ? t('whatsapp_evolution.stateOpen') : t('whatsapp_evolution.stateClosed') }}
            </UBadge>
          </div>
        </template>

        <div
          v-if="connected"
          class="space-y-4"
        >
          <div class="flex items-center gap-3">
            <div class="flex size-11 shrink-0 items-center justify-center rounded-full bg-green-500/10 text-green-600">
              <UIcon
                name="i-lucide-message-circle"
                class="size-6"
              />
            </div>
            <div class="min-w-0">
              <p class="font-medium truncate">
                {{ settings?.profile_name || t('whatsapp_evolution.clinicNumber') }}
              </p>
              <p class="text-sm text-gray-500">
                {{ settings?.connected_number || '—' }}
              </p>
            </div>
          </div>
          <p class="text-sm text-gray-500">
            {{ t('whatsapp_evolution.connectedHelp') }}
          </p>
          <div
            v-if="!confirmDisconnect"
            class="flex flex-wrap gap-2"
          >
            <UButton
              variant="outline"
              color="error"
              icon="i-lucide-unplug"
              @click="confirmDisconnect = true"
            >
              {{ t('whatsapp_evolution.disconnect') }}
            </UButton>
          </div>
          <div
            v-else
            class="rounded-lg border border-red-200 dark:border-red-900 p-3 space-y-3"
          >
            <p class="text-sm">
              {{ t('whatsapp_evolution.disconnectConfirm') }}
            </p>
            <div class="flex flex-wrap gap-2">
              <UButton
                color="error"
                :loading="disconnecting"
                @click="onDisconnect"
              >
                {{ t('whatsapp_evolution.disconnectYes') }}
              </UButton>
              <UButton
                variant="ghost"
                @click="confirmDisconnect = false"
              >
                {{ t('common.cancel') }}
              </UButton>
            </div>
          </div>
        </div>

        <div
          v-else
          class="space-y-4"
        >
          <ol class="text-sm text-gray-600 dark:text-gray-300 list-decimal ps-5 space-y-1">
            <li>{{ t('whatsapp_evolution.step1') }}</li>
            <li>{{ t('whatsapp_evolution.step2') }}</li>
            <li>{{ t('whatsapp_evolution.step3') }}</li>
          </ol>
          <div
            v-if="qr"
            class="flex flex-col items-center gap-2"
          >
            <img
              :src="qr"
              :alt="t('whatsapp_evolution.qrAlt')"
              class="size-64 rounded-lg border bg-white p-2"
            >
            <p class="text-xs text-gray-500 text-center">
              {{ t('whatsapp_evolution.qrWaiting') }}
            </p>
          </div>
          <UButton
            color="primary"
            icon="i-lucide-qr-code"
            :loading="connecting"
            :disabled="settings ? !settings.server_configured : false"
            @click="startConnect"
          >
            {{ qr ? t('whatsapp_evolution.newQr') : t('whatsapp_evolution.connect') }}
          </UButton>
        </div>

        <p
          v-if="settings?.last_error && !connected"
          class="mt-3 text-xs text-red-500 break-all"
        >
          {{ settings.last_error }}
        </p>
      </UCard>

      <UCard v-if="connected">
        <template #header>
          <span class="font-medium">{{ t('whatsapp_evolution.test') }}</span>
        </template>
        <p class="text-sm text-gray-500 mb-2">
          {{ t('whatsapp_evolution.testHelp') }}
        </p>
        <div class="flex flex-col sm:flex-row gap-2">
          <UInput
            v-model="testNumber"
            placeholder="+34 600 11 22 33"
            inputmode="tel"
            class="flex-1"
          />
          <UButton
            color="primary"
            icon="i-lucide-send"
            :loading="testing"
            :disabled="!testNumber"
            @click="onTest"
          >
            {{ t('whatsapp_evolution.sendTest') }}
          </UButton>
        </div>
      </UCard>
    </template>
  </div>
</template>
