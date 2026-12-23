import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const DIR = join(__dirname, '../../module_layers/documents/frontend/i18n/locales')

function keys(value: unknown, prefix = ''): string[] {
  if (value === null || typeof value !== 'object') return [prefix]
  return Object.entries(value as Record<string, unknown>).flatMap(([k, v]) => keys(v, prefix ? `${prefix}.${k}` : k))
}

describe('documents locales', () => {
  const files = readdirSync(DIR).filter(f => f.endsWith('.json'))
  const reference = new Set(keys(JSON.parse(readFileSync(join(DIR, 'es.json'), 'utf8'))))

  it('has the consents inbox namespace and the menu entry in es', () => {
    expect([...reference].some(k => k.startsWith('documents.consents.'))).toBe(true)
    expect(reference.has('nav.consents')).toBe(true)
  })

  it.each(files)('%s has the same keys as es and no mojibake', (file) => {
    const raw = readFileSync(join(DIR, file), 'utf8')
    expect(raw).not.toMatch(/\u00e2\u0080/)
    const own = new Set(keys(JSON.parse(raw)))
    expect([...reference].filter(k => !own.has(k))).toEqual([])
  })
})
