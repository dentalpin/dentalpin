// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import {
  canCancelMessage,
  channelIcon,
  formatOriginLabel,
  formatSkipReason,
  formatTemplateLabel,
  needsRetryDuplicateConfirm,
  statusBadgeColor
} from '#module-layers/notifications/frontend/utils/messageFormatting'

const esMessages = JSON.parse(
  readFileSync(
    resolve(__dirname, '../../../backend/app/modules/notifications/frontend/i18n/locales/notifications-es.json'),
    'utf-8'
  )
) as Record<string, unknown>

const hostEs = JSON.parse(
  readFileSync(resolve(__dirname, '../../i18n/locales/es.json'), 'utf-8')
) as Record<string, unknown>

function lookup(tree: Record<string, unknown>, key: string): string | undefined {
  let node: unknown = tree
  for (const part of key.split('.')) {
    if (node === null || typeof node !== 'object') return undefined
    node = (node as Record<string, unknown>)[part]
  }
  return typeof node === 'string' ? node : undefined
}

function t(key: string, params: Record<string, unknown> = {}): string {
  const raw = lookup(esMessages, key) ?? lookup(hostEs, key) ?? key
  return raw.replace(/\{(\w+)\}/g, (_, name: string) => String(params[name] ?? ''))
}

function te(key: string): boolean {
  return lookup(esMessages, key) !== undefined || lookup(hostEs, key) !== undefined
}

describe('messages log formatting helpers', () => {
  it('maps channels to icons and statuses to colors', () => {
    expect(channelIcon('email')).toBe('i-lucide-mail')
    expect(channelIcon('whatsapp')).toBe('i-lucide-message-circle')
    expect(channelIcon('sms')).toBe('i-lucide-smartphone')
    expect(channelIcon('push')).toBe('i-lucide-bell')
    expect(statusBadgeColor('failed')).toBe('error')
    expect(statusBadgeColor('awaiting_manual')).toBe('warning')
    expect(statusBadgeColor('queued')).toBe('info')
    expect(statusBadgeColor('sent')).toBe('success')
    expect(statusBadgeColor('skipped')).toBe('neutral')
  })

  it('formats concrete skip reasons including staff cancellations (new stable code and legacy rows) and per-type opt-outs', () => {
    expect(formatSkipReason('do_not_contact', t, te)).toBe('Paciente marcado como no contactar')
    expect(formatSkipReason('no_contact_address', t, te)).toBe('Sin dato de contacto para este canal')
    expect(formatSkipReason('channel_not_configured', t, te)).toBe('Canal sin configurar en la clínica')
    expect(formatSkipReason('cancelled_by_user:', t, te)).toBe('Cancelado por el personal')
    expect(formatSkipReason('cancelado por Ana Demo', t, te)).toBe('Cancelado por Ana Demo')
    expect(formatSkipReason('cancelled_by_user:Ana Demo', t, te)).toBe('Cancelado por Ana Demo')
    expect(formatSkipReason('patient_opted_out_of_welcome', t, te)).toContain('El paciente rechazó el tipo')
  })

  it('allows cancelling queued, awaiting_manual, and retrying failed outbound rows only', () => {
    expect(canCancelMessage({ direction: 'outbound', status: 'queued', attempts: 0, max_attempts: 5 })).toBe(true)
    expect(canCancelMessage({ direction: 'outbound', status: 'awaiting_manual', attempts: 1, max_attempts: 5 })).toBe(true)
    expect(canCancelMessage({ direction: 'outbound', status: 'failed', attempts: 2, max_attempts: 5 })).toBe(true)
    expect(canCancelMessage({ direction: 'outbound', status: 'failed', attempts: 5, max_attempts: 5 })).toBe(false)
    expect(canCancelMessage({ direction: 'outbound', status: 'sending', attempts: 1, max_attempts: 5 })).toBe(false)
    expect(canCancelMessage({ direction: 'outbound', status: 'sent', attempts: 1, max_attempts: 5 })).toBe(false)
    expect(canCancelMessage({ direction: 'inbound', status: 'queued', attempts: 0, max_attempts: 5 })).toBe(false)
  })

  it('requests duplicate-delivery confirmation before retrying rows with prior send metadata or too-old interruption', () => {
    expect(needsRetryDuplicateConfirm({ sent_at: '2026-12-20T10:00:00Z', provider_message_id: null, error_message: null })).toBe(true)
    expect(needsRetryDuplicateConfirm({ sent_at: null, provider_message_id: 'prov-1', error_message: null })).toBe(true)
    expect(needsRetryDuplicateConfirm({ sent_at: null, provider_message_id: null, error_message: 'interrupted while sending; too old to retry' })).toBe(true)
    expect(needsRetryDuplicateConfirm({ sent_at: null, provider_message_id: null, error_message: 'Interrupted while sending; too old to retry' })).toBe(true)
    expect(needsRetryDuplicateConfirm({ sent_at: null, provider_message_id: null, error_message: 'SMTP timeout' })).toBe(false)
  })

  it('formats origin and template labels', () => {
    expect(formatOriginLabel(null, 'outbound', t, te)).toBe('Manual')
    expect(formatOriginLabel('appointment.scheduled', 'outbound', t, te)).toBe('Cita programada')
    expect(formatOriginLabel(null, 'inbound', t, te)).toBe('Respuesta del paciente')
    expect(formatTemplateLabel('reply', t, te)).toBe('Respuesta de conversación')
    expect(formatTemplateLabel('custom_unknown_key', t, te)).toBe('custom_unknown_key')
  })
})
