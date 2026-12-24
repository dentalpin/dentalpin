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

interface TimedAppointment {
  apt: Appointment
  start: number
  end: number
}

/**
 * Partition overlapping appointments into transitive groups, sorted by start time.
 */
function buildOverlapGroups(profAppointments: Appointment[]): TimedAppointment[][] {
  if (profAppointments.length === 0) return []

  const items: TimedAppointment[] = profAppointments.map(apt => ({
    apt,
    start: new Date(apt.start_time).getTime(),
    end: new Date(apt.end_time).getTime()
  }))
  items.sort((a, b) => a.start - b.start || a.end - b.end || a.apt.id.localeCompare(b.apt.id))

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

  const result: TimedAppointment[][] = []
  for (const g of groups.values()) {
    g.sort((a, b) => items[a]!.start - items[b]!.start || items[a]!.end - items[b]!.end)
    result.push(g.map(idx => items[idx]!))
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
    group.forEach((entry, columnIndex) => {
      result.set(entry.apt.id, { index: columnIndex, total })
    })
  }
  return result
}

/**
 * Assign each appointment in a connected overlap group to the first lane
 * that is free at its start time (`laneEnd <= start`). Returns the lane
 * assignment per appointment and the total number of concurrent lanes.
 */
function assignLanes(group: TimedAppointment[]): {
  assigned: Array<TimedAppointment & { lane: number }>
  laneCount: number
} {
  const laneEndTimes: number[] = []
  const assigned: Array<TimedAppointment & { lane: number }> = []

  for (const entry of group) {
    let lane = laneEndTimes.findIndex(endTime => endTime <= entry.start)
    if (lane === -1) {
      lane = laneEndTimes.length
      laneEndTimes.push(entry.end)
    } else {
      laneEndTimes[lane] = entry.end
    }
    assigned.push({ ...entry, lane })
  }

  return { assigned, laneCount: laneEndTimes.length }
}

/**
 * Compute lane-based side-by-side overlap layout with a minimum card width.
 *
 * Appointments inside each transitive overlap group are packed into the
 * minimum number of concurrent lanes (first free lane at start time). Card
 * width is driven by lane count rather than total group size so a staggered
 * chain of visits (e.g. 8 one-hour visits starting every 30 min) uses only
 * 2 lanes. When lanes exceed column capacity at `minCardWidth`, only the
 * overflow lanes are hidden and one `+K` pill is emitted per overlapping
 * time cluster of hidden appointments.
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
    const { assigned, laneCount } = assignLanes(group)
    const baseGroupId = group[0]!.apt.id
    const fitsAll = laneCount <= 1 || laneCount * minCardWidth <= effectiveColumnWidth

    if (fitsAll) {
      const cardWidthPx = effectiveColumnWidth / Math.max(1, laneCount)
      for (const entry of assigned) {
        items.set(entry.apt.id, {
          index: entry.lane,
          total: laneCount,
          visibleCount: laneCount,
          hidden: false,
          hasOverflow: false,
          groupId: baseGroupId,
          cardWidthPx
        })
      }
      continue
    }

    const effectivePillWidth = Math.min(pillWidth, Math.max(24, effectiveColumnWidth * 0.4))
    const availableWidth = Math.max(minCardWidth, effectiveColumnWidth - effectivePillWidth)
    const visibleCount = Math.min(laneCount - 1, Math.max(1, Math.floor(availableWidth / minCardWidth)))

    const hiddenEntries = assigned.filter(entry => entry.lane >= visibleCount)
    const hiddenClusters = buildOverlapGroups(hiddenEntries.map(entry => entry.apt))

    const clusterRanges = hiddenClusters.map(cluster => ({
      start: cluster[0]!.start,
      end: Math.max(...cluster.map(c => c.end))
    }))

    for (const entry of assigned) {
      const hidden = entry.lane >= visibleCount
      const overlapsHiddenCluster = hidden || clusterRanges.some(
        range => entry.start < range.end && entry.end > range.start
      )
      const cardWidthPx = overlapsHiddenCluster
        ? availableWidth / visibleCount
        : effectiveColumnWidth / visibleCount

      items.set(entry.apt.id, {
        index: entry.lane,
        total: laneCount,
        visibleCount,
        hidden,
        hasOverflow: overlapsHiddenCluster,
        groupId: baseGroupId,
        cardWidthPx
      })
    }

    const allGroupAppointments = group.map(entry => entry.apt)
    hiddenClusters.forEach((cluster, clusterIdx) => {
      const hiddenAppointments = cluster.map(entry => entry.apt)
      overflows.push({
        groupId: `${baseGroupId}-${clusterIdx}`,
        startTime: appointmentClockTime(hiddenAppointments[0]!.start_time),
        hiddenAppointments,
        allAppointments: allGroupAppointments
      })
    })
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
