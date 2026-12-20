import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { describe, expect, it } from 'vitest'
import en from '../../i18n/locales/en.json'
import { useReports } from '../../../backend/app/modules/reports/frontend/composables/useReports'

mockNuxtImport('useI18n', () => () => ({ t: (key: string) => `t:${key}`, locale: { value: 'en' } }))
mockNuxtImport('useApi', () => () => ({ get: async () => ({ data: [] }) }))
mockNuxtImport('useCurrency', () => () => ({ format: (n: number) => String(n) }))

// The statuses the backend can store and return from /reports/budgets/by-status.
function backendBudgetStatuses(): string[] {
  const src = readFileSync(
    resolve(__dirname, '../../../backend/app/modules/budget/schemas.py'),
    'utf8'
  )
  const block = src.match(/^BudgetStatus = Literal\[([\s\S]*?)^\]/m)
  if (!block) throw new Error('BudgetStatus Literal not found in budget/schemas.py')
  return [...block[1]!.matchAll(/"([a-z_]+)"/g)].map(m => m[1]!)
}

describe('Budgets report status labels', () => {
  const statuses = backendBudgetStatuses()

  it('reads the backend status set', () => {
    expect(statuses).toContain('sent')
    expect(statuses.length).toBeGreaterThanOrEqual(7)
  })

  it.each(statuses)('labels %s through budget.status.*', (status) => {
    const { getBudgetStatusLabel } = useReports()
    expect(getBudgetStatusLabel(status)).toBe(`t:budget.status.${status}`)
    expect((en.budget.status as Record<string, string>)[status]).toBeTruthy()
  })
})
