// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import {
  channelIcon,
  formatOriginLabel,
  formatSkipReason,
  formatTemplateLabel,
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

  it('formats concrete skip reasons including staff cancellations and per-type opt-outs', () => {
    expect(formatSkipReason('do_not_contact', t, te)).toBe('Paciente marcado como no contactar')
    expect(formatSkipReason('no_contact_address', t, te)).toBe('Sin dato de contacto para este canal')
    expect(formatSkipReason('channel_not_configured', t, te)).toBe('Canal sin configurar en la clínica')
    expect(formatSkipReason('cancelado por Ana Demo', t, te)).toBe('Cancelado por Ana Demo')
    expect(formatSkipReason('patient_opted_out_of_welcome', t, te)).toContain('El paciente rechazó el tipo')
  })

  it('formats origin and template labels', () => {
    expect(formatOriginLabel(null, 'outbound', t, te)).toBe('Manual')
    expect(formatOriginLabel('appointment.scheduled', 'outbound', t, te)).toBe('Cita programada')
    expect(formatOriginLabel(null, 'inbound', t, te)).toBe('Respuesta del paciente')
    expect(formatTemplateLabel('reply', t, te)).toBe('Respuesta de conversación')
    expect(formatTemplateLabel('custom_unknown_key', t, te)).toBe('custom_unknown_key')
  })
})
