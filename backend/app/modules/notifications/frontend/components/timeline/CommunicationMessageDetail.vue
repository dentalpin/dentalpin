<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import { errorDetail } from '~~/app/utils/error'
import { intlLocale } from '~~/app/utils/intlLocale'
import { emailPreview } from '../../utils/emailPreview'
import {
  canCancelMessage,
  formatSkipReason,
  formatTemplateLabel,
  needsRetryDuplicateConfirm
} from '../../utils/messageFormatting'
import { useMessageDetail } from '../../composables/useMessageDetail'
import { useMessageLogs } from '../../composables/useMessageLogs'
import PatientConsentStatusCard from '../messages/PatientConsentStatusCard.vue'

/**
 * Slideover with the details of one communication message, opened from the
 * patient timeline through the `patient.timeline.entryDetail` slot (#1611)
 * and reused by the Messages log table and the patient Messages tab.
 * HTML email only ever goes into a sandboxed iframe, never into the page.
 */
const props = defineProps<{
  ctx: { sourceTable: string, sourceId: string, close: () => void, onChanged?: () => void }
}>()

const { t, te, locale } = useI18n()
const { can } = usePermissions()
const toast = useToast()
const { detail, loading, failed, load } = useMessageDetail()
const { retryMessage, cancelMessage } = useMessageLogs()
const open = ref(true)
const acting = ref(false)
const retryConfirmOpen = ref(false)

watch(() => props.ctx.sourceId, id => load(id), { immediate: true })

const canManage = computed(() => can(PERMISSIONS.notifications.logsManage))
const canRetry = computed(() =>
  canManage.value && detail.value?.direction === 'outbound' && detail.value?.status === 'failed'
)
const canCancel = computed(() =>
  canManage.value && detail.value !== null && canCancelMessage(detail.value)
)

function onOpenChange(value: boolean) {
  open.value = value
  if (!value) props.ctx.close()
}

function when(value: string | null): string | null {
  if (!value) return null
  return new Date(value).toLocaleString(intlLocale(locale.value), { dateStyle: 'medium', timeStyle: 'short' })
}

function translated(prefix: string, code: string | null): string | null {
  if (!code) return null
  const key = `notifications.messageDetail.${prefix}.${code}`
  return te(key) ? t(key) : code
}

function onRetry() {
  if (!detail.value || acting.value) return
  if (needsRetryDuplicateConfirm(detail.value)) {
    retryConfirmOpen.value = true
    return
  }
  void executeRetry()
}

async function confirmDuplicateRetry() {
  retryConfirmOpen.value = false
  await executeRetry()
}

async function executeRetry() {
  if (!detail.value || acting.value) return
  acting.value = true
  try {
    const res = await retryMessage(detail.value.id)
    if (res.data.status === 'skipped') {
      toast.add({
        title: t('notifications.messages.actions.retrySkipped'),
        description: formatSkipReason(res.data.status_reason, t, te),
        color: 'warning'
      })
    } else {
      toast.add({
        title: t('notifications.messages.actions.retrySuccess'),
        color: 'success'
      })
    }
    await load(detail.value.id)
    props.ctx.onChanged?.()
  } catch (e: unknown) {
    toast.add({
      title: t('notifications.messages.actions.retryError'),
      description: errorDetail(e),
      color: 'error'
    })
  } finally {
    acting.value = false
  }
}

async function onCancel() {
  if (!detail.value || acting.value) return
  acting.value = true
  try {
    await cancelMessage(detail.value.id)
    toast.add({
      title: t('notifications.messages.actions.cancelSuccess'),
      color: 'success'
    })
    await load(detail.value.id)
    props.ctx.onChanged?.()
  } catch (e: unknown) {
    toast.add({
      title: t('notifications.messages.actions.cancelError'),
      description: errorDetail(e),
      color: 'error'
    })
  } finally {
    acting.value = false
  }
}

const rows = computed(() => {
  const d = detail.value
  if (!d) return []
  const labels = (name: string) => t(`notifications.messageDetail.fields.${name}`)
  const trigger = d.triggered_by_user_name
    ?? (d.triggered_by_event ? t('notifications.messageDetail.triggeredByEvent', { event: d.triggered_by_event }) : null)
  const list: Array<[string, string | null]> = [
    [labels('channel'), translated('channels', d.channel)],
    [labels('direction'), translated('directions', d.direction)],
    [labels('recipient'), d.recipient],
    [labels('template'), formatTemplateLabel(d.template_key, t, te)],
    [labels('subject'), d.subject],
    [labels('status'), translated('statuses', d.status)],
    [labels('attempts'), d.direction === 'outbound' && d.attempts > 0
      ? t('notifications.messageDetail.attemptsValue', { count: d.attempts, max: d.max_attempts })
      : null],
    [labels('nextAttempt'), d.status === 'failed' ? when(d.next_attempt_at) : null],
    [labels('provider'), d.provider],
    [labels('created'), when(d.created_at)],
    [labels('sent'), when(d.sent_at)],
    [labels('delivered'), when(d.delivered_at)],
    [labels('read'), when(d.read_at)],
    [labels('triggeredBy'), trigger]
  ]
  return list.filter((row): row is [string, string] => !!row[1])
})

const frame = computed(() => {
  const html = detail.value?.content?.html
  return html ? emailPreview(html) : ''
})
</script>

<template>
  <USlideover
    :open="open"
    side="right"
    :title="t('notifications.messageDetail.title')"
    :description="t('notifications.messageDetail.description')"
    :ui="{ content: 'w-[640px] max-w-[95vw] bg-surface' }"
    @update:open="onOpenChange"
  >
    <template #body>
      <div
        class="space-y-5"
        data-testid="message-detail"
      >
        <USkeleton
          v-if="loading"
          class="h-40 w-full"
        />

        <p
          v-else-if="failed"
          class="text-sm text-error"
          role="alert"
        >
          {{ t('notifications.messageDetail.loadError') }}
        </p>

        <template v-else-if="detail">
          <dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
            <template
              v-for="[label, value] in rows"
              :key="label"
            >
              <dt class="text-muted">
                {{ label }}
              </dt>
              <dd class="min-w-0 break-words text-default">
                {{ value }}
              </dd>
            </template>
          </dl>

          <p
            v-if="detail.sent_manually"
            class="text-caption text-muted"
          >
            {{ t('notifications.messageDetail.manualSend') }}
          </p>

          <div
            v-if="detail.error_message"
            class="rounded-md border border-error/40 bg-error/5 p-3 text-sm"
            role="alert"
          >
            <p class="font-medium text-error">
              {{ t('notifications.messageDetail.error') }}
            </p>
            <p class="mt-1 break-words whitespace-pre-line">
              {{ detail.error_message }}
            </p>
          </div>

          <div
            v-if="detail.status_reason"
            class="rounded-md border border-default bg-surface-muted p-3 text-sm"
          >
            <p class="font-medium">
              {{ t('notifications.messageDetail.skipReason') }}
            </p>
            <p class="mt-1 break-words">
              {{ formatSkipReason(detail.status_reason, t, te) }}
            </p>
          </div>

          <div
            v-if="canRetry || canCancel"
            class="flex flex-wrap items-center gap-2"
          >
            <UButton
              v-if="canRetry"
              color="primary"
              variant="soft"
              size="sm"
              icon="i-lucide-rotate-cw"
              :loading="acting"
              :label="t('notifications.messages.actions.retry')"
              data-testid="detail-retry-button"
              @click="onRetry"
            />
            <UButton
              v-if="canCancel"
              color="error"
              variant="soft"
              size="sm"
              icon="i-lucide-x-circle"
              :loading="acting"
              :label="t('notifications.messages.actions.cancel')"
              data-testid="detail-cancel-button"
              @click="onCancel"
            />
          </div>

          <PatientConsentStatusCard
            v-if="detail.patient_id"
            :patient-id="detail.patient_id"
            compact
          />

          <section class="space-y-2">
            <h3 class="text-sm font-semibold">
              {{ t('notifications.messageDetail.content.title') }}
            </h3>

            <template v-if="detail.content">
              <div
                v-if="detail.content.rerendered"
                class="rounded-md bg-surface-sunken p-2 text-caption text-muted"
                data-testid="message-rerendered"
              >
                <p class="font-medium text-default">
                  {{ t('notifications.messageDetail.content.rerendered') }}
                </p>
                <p>{{ t('notifications.messageDetail.content.rerenderedHint') }}</p>
              </div>

              <iframe
                v-if="frame"
                :title="t('notifications.messageDetail.content.emailFrame')"
                :srcdoc="frame"
                sandbox=""
                referrerpolicy="no-referrer"
                class="h-[32rem] max-h-[60vh] w-full rounded-md border border-default bg-white"
              />

              <template v-if="detail.content.text">
                <p
                  v-if="frame"
                  class="pt-2 text-caption font-medium text-muted"
                >
                  {{ t('notifications.messageDetail.content.textVersion') }}
                </p>
                <pre class="whitespace-pre-wrap break-words rounded-md border border-default bg-surface-muted p-3 font-sans text-sm">{{ detail.content.text }}</pre>
              </template>
            </template>

            <p
              v-else
              class="text-sm text-muted"
              data-testid="message-content-unavailable"
            >
              {{ translated('reasons', detail.content_unavailable_reason) }}
            </p>
          </section>
        </template>

        <div class="flex justify-end">
          <UButton
            color="neutral"
            variant="outline"
            :label="t('notifications.messageDetail.close')"
            @click="onOpenChange(false)"
          />
        </div>
      </div>
    </template>
  </USlideover>

  <UModal
    v-model:open="retryConfirmOpen"
    :title="t('notifications.messages.actions.retryDuplicateTitle')"
    :description="t('notifications.messages.actions.retryDuplicateDescription')"
    data-testid="detail-retry-duplicate-confirm-modal"
  >
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton
          color="neutral"
          variant="outline"
          :label="t('notifications.messages.actions.cancel')"
          @click="retryConfirmOpen = false"
        />
        <UButton
          color="warning"
          variant="solid"
          icon="i-lucide-rotate-cw"
          :label="t('notifications.messages.actions.retryDuplicateConfirm')"
          data-testid="detail-retry-duplicate-confirm"
          @click="confirmDuplicateRetry"
        />
      </div>
    </template>
  </UModal>
</template>
