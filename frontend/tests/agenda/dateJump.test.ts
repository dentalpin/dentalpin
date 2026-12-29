import { mountSuspended, mockNuxtImport } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  addMonthsClamped,
  buildMonthGrid,
  jumpShortcuts,
  mondayOf
} from '#module-layers/agenda/frontend/utils/dateJump'
import { formatLocalDate } from '#module-layers/agenda/frontend/utils/date'
import AgendaDateJumpPanel from '#module-layers/agenda/frontend/components/clinical/AgendaDateJumpPanel.vue'

const { raw } = vi.hoisted(() => ({ raw: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ raw }))

const key = (d: Date) => formatLocalDate(d)

describe('dateJump helpers', () => {
  it('weeks start on Monday (including a Sunday)', () => {
    expect(key(mondayOf(new Date(2027, 2, 29)))).toBe('2027-03-29') // Monday
    expect(key(mondayOf(new Date(2027, 3, 4)))).toBe('2027-03-29') // Sunday
  })

  it('clamps to the end of a shorter month instead of overflowing', () => {
    expect(key(addMonthsClamped(new Date(2027, 0, 31), 1))).toBe('2027-02-28')
    expect(key(addMonthsClamped(new Date(2028, 0, 31), 1))).toBe('2028-02-29')
    expect(key(addMonthsClamped(new Date(2026, 7, 31), 3))).toBe('2026-11-30')
    expect(key(addMonthsClamped(new Date(2026, 11, 29), 3))).toBe('2027-03-29')
  })

  it('computes shortcuts from today', () => {
    const s = Object.fromEntries(jumpShortcuts(new Date(2026, 11, 29)).map(x => [x.id, key(x.date)]))
    expect(s).toEqual({
      in2Weeks: '2027-01-12',
      in1Month: '2027-01-29',
      in3Months: '2027-03-29',
      in6Months: '2027-06-29'
    })
  })

  it('builds six Monday-first weeks', () => {
    const grid = buildMonthGrid(2027, 2) // March 2027 starts on a Monday
    expect(grid).toHaveLength(42)
    expect(key(grid[0]!.date)).toBe('2027-03-01')
    expect(grid[0]!.date.getDay()).toBe(1)
    expect(grid.filter(c => c.inMonth)).toHaveLength(31)
    const feb = buildMonthGrid(2027, 1) // Feb 2027 starts on a Monday too
    expect(key(feb[0]!.date)).toBe('2027-02-01')
    const apr = buildMonthGrid(2027, 3) // April 2027 starts on a Thursday
    expect(key(apr[0]!.date)).toBe('2027-03-29')
  })
})

describe('AgendaDateJumpPanel', () => {
  beforeEach(() => {
    raw.mockReset()
    raw.mockResolvedValue({
      ok: true,
      json: async () => ({
        data: [
          { professional_id: 'p1', date: '2027-03-03', count: 2 },
          { professional_id: 'p2', date: '2027-03-05', count: 1 }
        ]
      })
    })
  })

  const mountPanel = (extra: Record<string, unknown> = {}) =>
    mountSuspended(AgendaDateJumpPanel, {
      props: {
        today: new Date(2026, 11, 29),
        rangeStart: new Date(2027, 2, 29),
        rangeEnd: new Date(2027, 2, 29),
        ...extra
      }
    })

  it('emits the date for a shortcut and for a day', async () => {
    const w = await mountPanel()
    await w.get('[data-testid="date-jump-in3Months"]').trigger('click')
    await w.get('[data-testid="date-jump-day-2027-03-10"]').trigger('click')
    const emitted = w.emitted('select')!.map(e => key(e[0] as Date))
    expect(emitted).toEqual(['2027-03-29', '2027-03-10'])
  })

  it('moves between months and keeps six rows', async () => {
    const w = await mountPanel()
    expect(w.findAll('[data-testid^="date-jump-day-"]')).toHaveLength(42)
    await w.get('[data-testid="date-jump-next-month"]').trigger('click')
    expect(w.find('[data-testid="date-jump-day-2027-04-15"]').exists()).toBe(true)
    // 3 months → April still reachable from the shortcut, never overflows.
    expect(w.findAll('[data-testid^="date-jump-day-"]')).toHaveLength(42)
  })

  it('marks days with appointments and honours the professional filter', async () => {
    const all = await mountPanel()
    await vi.waitFor(() => expect(all.findAll('[data-testid="date-jump-dot"]')).toHaveLength(2))
    const only = await mountPanel({ professionalIds: ['p1'] })
    await vi.waitFor(() => expect(only.findAll('[data-testid="date-jump-dot"]')).toHaveLength(1))
    expect(only.get('[data-testid="date-jump-day-2027-03-03"]').find('[data-testid="date-jump-dot"]').exists()).toBe(true)
    // The request covers exactly the 42 visible days (under the 62-day cap).
    const url = String(raw.mock.calls[0]![0])
    expect(url).toContain('start=2027-03-01')
    expect(url).toContain('end=2027-04-11')
  })

  it('still works without dots when the request fails', async () => {
    raw.mockResolvedValue({ ok: false, status: 500 })
    const w = await mountPanel()
    await w.get('[data-testid="date-jump-day-2027-03-10"]').trigger('click')
    expect(w.findAll('[data-testid="date-jump-dot"]')).toHaveLength(0)
    expect(w.emitted('select')).toHaveLength(1)
  })
})
