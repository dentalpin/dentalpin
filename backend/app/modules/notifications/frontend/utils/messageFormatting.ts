export type BadgeColor = 'error' | 'warning' | 'info' | 'success' | 'neutral'

export type TranslateFn = (key: string, params?: Record<string, unknown>) => string
export type HasKeyFn = (key: string) => boolean

const CHANNEL_ICONS: Record<string, string> = {
  email: 'i-lucide-mail',
  whatsapp: 'i-lucide-message-circle',
  sms: 'i-lucide-smartphone',
  push: 'i-lucide-bell'
}

export function channelIcon(channel: string): string {
  return CHANNEL_ICONS[channel] ?? 'i-lucide-send'
}

export function statusBadgeColor(status: string): BadgeColor {
  switch (status) {
    case 'failed':
      return 'error'
    case 'awaiting_manual':
      return 'warning'
    case 'queued':
    case 'sending':
      return 'info'
    case 'sent':
    case 'delivered':
    case 'read':
      return 'success'
    default:
      return 'neutral'
  }
}

export function formatTemplateLabel(templateKey: string, t: TranslateFn, te: HasKeyFn): string {
  const typeKey = `notifications.types.${templateKey}`
  if (te(typeKey)) return t(typeKey)
  const extraKey = `notifications.messages.templates.${templateKey}`
  if (te(extraKey)) return t(extraKey)
  return templateKey
}

const CANCELLED_PREFIX_ES = 'cancelado por '
const CANCELLED_PREFIX_CODE = 'cancelled_by_user:'

export function formatSkipReason(reason: string | null, t: TranslateFn, te: HasKeyFn): string {
  if (!reason) return ''

  if (reason.startsWith(CANCELLED_PREFIX_ES)) {
    const user = reason.slice(CANCELLED_PREFIX_ES.length).trim()
    const key = 'notifications.messages.skipReasons.cancelledBy'
    return te(key) ? t(key, { user }) : reason
  }
  if (reason.startsWith(CANCELLED_PREFIX_CODE)) {
    const user = reason.slice(CANCELLED_PREFIX_CODE.length).trim()
    const key = 'notifications.messages.skipReasons.cancelledBy'
    return te(key) ? t(key, { user }) : reason
  }

  if (reason.startsWith('patient_opted_out_of_')) {
    const typeKey = reason.slice('patient_opted_out_of_'.length)
    const typeLabel = formatTemplateLabel(typeKey, t, te)
    const key = 'notifications.messages.skipReasons.patientOptedOutOfType'
    return te(key) ? t(key, { type: typeLabel }) : reason
  }

  const msgKey = `notifications.messages.skipReasons.${reason}`
  if (te(msgKey)) return t(msgKey)

  const legacyKey = `notifications.messageDetail.skipReasons.${reason}`
  if (te(legacyKey)) return t(legacyKey)

  return reason
}

export function formatOriginLabel(
  triggeredByEvent: string | null,
  direction: string,
  t: TranslateFn,
  te: HasKeyFn
): string {
  if (direction === 'inbound') {
    const key = 'notifications.messages.origin.inbound'
    return te(key) ? t(key) : 'inbound'
  }
  if (!triggeredByEvent) {
    const key = 'notifications.messages.origin.manual'
    return te(key) ? t(key) : 'manual'
  }
  const eventKey = `notifications.messages.events.${triggeredByEvent.replaceAll('.', '_')}`
  if (te(eventKey)) return t(eventKey)
  return triggeredByEvent
}
