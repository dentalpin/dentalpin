// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { readFileSync, readdirSync } from 'node:fs'
import { resolve } from 'node:path'

/**
 * The Spanish term "colegiado" only belongs in the Spanish locale (#1917).
 * Every other host locale must keep a localized `settings.professionalId`
 * label without a trailing "(colegiado)" qualifier.
 */

const LOCALES_DIR = resolve(__dirname, '../../i18n/locales')
const OVERLAY_LOCALES = new Set(['pt-BR.json'])

interface HostLocale {
  settings?: {
    professionalId?: string
  }
}

function readProfessionalId(file: string): string | undefined {
  const parsed = JSON.parse(readFileSync(resolve(LOCALES_DIR, file), 'utf-8')) as HostLocale
  return parsed.settings?.professionalId
}

describe('settings.professionalId locale labels', () => {
  const nonEsLocales = readdirSync(LOCALES_DIR)
    .filter(f => f.endsWith('.json') && f !== 'es.json')
    .sort()

  it('keeps the Spanish label and covers every non-Spanish host locale', () => {
    expect(readProfessionalId('es.json')).toBe('Nº de colegiado')
    expect(nonEsLocales.filter(f => !OVERLAY_LOCALES.has(f)).length).toBeGreaterThanOrEqual(13)
  })

  for (const file of nonEsLocales) {
    it(`${file}: does not include "colegiado" in settings.professionalId`, () => {
      const label = readProfessionalId(file)
      if (OVERLAY_LOCALES.has(file) && label === undefined) return
      expect((label ?? '').trim().length).toBeGreaterThan(0)
      expect(label).not.toMatch(/colegiado/i)
    })
  }
})
