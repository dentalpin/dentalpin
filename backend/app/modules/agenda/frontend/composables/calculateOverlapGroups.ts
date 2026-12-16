import type { Appointment } from '~~/app/types'
import { appointmentClockTime } from '../utils/agendaGrid'

export const MIN_OVERLAP_CARD_WIDTH = 64
export const OVERFLOW_PILL_WIDTH = 36

export interface OverlapLayoutItem {
  index: number
  total: number
  visibleCount: number
  hidden: boolean
  hasOverflow: boolean
  groupId: string
  cardWidthPx: number
}

export interface OverlapOverflowGroup {
  groupId: string
  startTime: string
  hiddenAppointments: Appointment[]
  allAppointments: Appointment[]
}

export interface OverlapLayoutResult {
  items: Map<string, OverlapLayoutItem>
  overflows: OverlapOverflowGroup[]
}

/**
 * Partition overlapping appointments into transitive groups, sorted by start time.
 */
function buildOverlapGroups(profAppointments: Appointment[]): Appointment[][] {
  if (profAppointments.length === 0) return []

  const items = profAppointments.map(apt => ({
    apt,
    start: new Date(apt.start_time).getTime(),
    end: new Date(apt.end_time).getTime()
  }))
  items.sort((a, b) => a.start - b.start || a.end - b.end)

  // DSU
  const parent = new Array(items.length).fill(0).map((_, i) => i)
  const rank = new Array(items.length).fill(0)
  function find(i: number): number {
    while (parent[i] !== i) {
      parent[i] = parent[parent[i]!]!
      i = parent[i]!
    }
    return i
  }
  function union(a: number, b: number): void {
    const ra = find(a)
    const rb = find(b)
    if (ra === rb) return
    if (rank[ra]! < rank[rb]!) parent[ra] = rb
    else if (rank[ra]! > rank[rb]!) parent[rb] = ra
    else {
      parent[rb] = ra
      rank[ra]!++
    }
  }

  // Active = items whose interval ends after the current item's start.
  // Maintained sorted by `end` ascending so we can drop expired ones.
  const active: number[] = []
  for (let i = 0; i < items.length; i++) {
    const cur = items[i]!
    while (active.length && items[active[0]!]!.end <= cur.start) active.shift()
    for (const j of active) union(i, j)
    active.push(i)
    active.sort((x, y) => items[x]!.end - items[y]!.end)
  }

  const groups = new Map<number, number[]>()
  for (let i = 0; i < items.length; i++) {
    const root = find(i)
    let g = groups.get(root)
    if (!g) {
      g = []
      groups.set(root, g)
    }
    g.push(i)
  }

  const result: Appointment[][] = []
  for (const g of groups.values()) {
    g.sort((a, b) => items[a]!.start - items[b]!.start || items[a]!.end - items[b]!.end)
    result.push(g.map(idx => items[idx]!.apt))
  }
  return result
}

/**
 * Group overlapping appointments and return `{ index, total }` per id.
 *
 * Two appointments belong to the same group if their time intervals
 * overlap, transitively. Index/total drive the side-by-side column
 * layout in the calendar views.
 */
export function calculateOverlapGroups(
  profAppointments: Appointment[]
): Map<string, { index: number, total: number }> {
  const result = new Map<string, { index: number, total: number }>()
  for (const group of buildOverlapGroups(profAppointments)) {
    const total = group.length
    group.forEach((apt, columnIndex) => {
      result.set(apt.id, { index: columnIndex, total })
    })
  }
  return result
}

/**
 * Compute side-by-side overlap layout with a minimum card width.
 *
 * When a group does not fit inside `columnWidthPx` at `minCardWidth` per card,
 * only the first `N` cards stay rendered and the remaining `K` are collapsed
 * into an overflow pill descriptor.
 */
export function layoutOverlapGroups(
  columnAppointments: Appointment[],
  columnWidthPx: number,
  options?: { minCardWidth?: number, pillWidth?: number }
): OverlapLayoutResult {
  const minCardWidth = options?.minCardWidth ?? MIN_OVERLAP_CARD_WIDTH
  const pillWidth = options?.pillWidth ?? OVERFLOW_PILL_WIDTH
  const items = new Map<string, OverlapLayoutItem>()
  const overflows: OverlapOverflowGroup[] = []

  const effectiveColumnWidth = columnWidthPx > 0 ? columnWidthPx : minCardWidth * 2

  for (const group of buildOverlapGroups(columnAppointments)) {
    const total = group.length
    const groupId = group[0]!.id
    const fitsAll = total <= 1 || total * minCardWidth <= effectiveColumnWidth

    if (fitsAll) {
      const cardWidthPx = effectiveColumnWidth / total
      group.forEach((apt, index) => {
        items.set(apt.id, {
          index,
          total,
          visibleCount: total,
          hidden: false,
          hasOverflow: false,
          groupId,
          cardWidthPx
        })
      })
      continue
    }

    const effectivePillWidth = Math.min(pillWidth, Math.max(24, effectiveColumnWidth * 0.4))
    const availableWidth = Math.max(minCardWidth, effectiveColumnWidth - effectivePillWidth)
    const visibleCount = Math.min(total - 1, Math.max(1, Math.floor(availableWidth / minCardWidth)))
    const cardWidthPx = availableWidth / visibleCount

    const hiddenAppointments: Appointment[] = []
    group.forEach((apt, index) => {
      const hidden = index >= visibleCount
      if (hidden) hiddenAppointments.push(apt)
      items.set(apt.id, {
        index,
        total,
        visibleCount,
        hidden,
        hasOverflow: true,
        groupId,
        cardWidthPx
      })
    })

    if (hiddenAppointments.length > 0) {
      overflows.push({
        groupId,
        startTime: appointmentClockTime(hiddenAppointments[0]!.start_time),
        hiddenAppointments,
        allAppointments: group
      })
    }
  }

  return { items, overflows }
}

/**
 * Horizontal CSS positioning for a visible appointment card inside its column.
 */
export function getOverlapItemStyle(
  item: OverlapLayoutItem | undefined,
  pillWidth: number = OVERFLOW_PILL_WIDTH
): Record<string, string> {
  if (!item || (item.visibleCount <= 1 && !item.hasOverflow)) {
    return { left: '2px', right: '2px' }
  }

  if (!item.hasOverflow) {
    const widthPercent = 100 / item.visibleCount
    const leftPercent = item.index * widthPercent
    return {
      left: `calc(${leftPercent}% + 1px)`,
      width: `calc(${widthPercent}% - 2px)`,
      right: 'auto'
    }
  }

  const slotShare = 1 / item.visibleCount
  const indexRatio = item.index * slotShare
  return {
    left: `calc((100% - ${pillWidth}px) * ${indexRatio} + 1px)`,
    width: `calc((100% - ${pillWidth}px) * ${slotShare} - 2px)`,
    right: 'auto'
  }
}
