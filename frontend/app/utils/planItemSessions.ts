import type { PlanItemSession } from '~/types'

export interface NextSessionInfo {
  /** Position of the next pending session among all of the item's sessions (1-based). */
  number: number
  /** How many sessions the item has. */
  total: number
  /** Amount of that next session. */
  amount: number
  /** Sum of the item's sessions that are not cancelled. */
  itemTotal: number
  /**
   * `instalment` when the sessions are the numbered "k/N" instalments of a
   * monthly fee; `session` for treatments done in stages (which may differ in amount).
   */
  kind: 'instalment' | 'session'
  /** The session's own label when it is a stage name, not a "k/N" instalment. */
  stageLabel: string | null
}

const INSTALMENT_LABEL = /\d+\s*\/\s*\d+\s*$/

function toNumber(value: number | string | null | undefined): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

/**
 * Which session the next "mark as performed" will complete for a plan item.
 *
 * The backend completes the lowest-sequence pending session, so that is the one
 * described here. Returns ``null`` for single-session items (or when no session is
 * known / pending): callers then keep showing the item's total as before.
 */
export function nextPendingSession(
  sessions: PlanItemSession[] | null | undefined
): NextSessionInfo | null {
  if (!sessions || sessions.length < 2) return null
  const ordered = [...sessions].sort((a, b) => a.sequence - b.sequence)
  const index = ordered.findIndex(s => s.status === 'pending')
  const next = index >= 0 ? ordered[index] : undefined
  if (!next) return null
  const isInstalment = ordered.every(s => !!s.label && INSTALMENT_LABEL.test(s.label))
  return {
    number: index + 1,
    total: ordered.length,
    amount: toNumber(next.amount),
    itemTotal: ordered
      .filter(s => s.status !== 'cancelled')
      .reduce((sum, s) => sum + toNumber(s.amount), 0),
    kind: isInstalment ? 'instalment' : 'session',
    stageLabel: isInstalment ? null : (next.label?.trim() || null)
  }
}

/** "Siguiente cuota: 3 de 12" / "Siguiente sesión: 2 de 3". */
export function nextSessionText(
  info: NextSessionInfo,
  t: (key: string, params?: Record<string, unknown>) => string
): string {
  const key = info.kind === 'instalment'
    ? 'treatmentPlans.nextSession.instalment'
    : 'treatmentPlans.nextSession.session'
  const text = t(key, { n: info.number, total: info.total })
  return info.stageLabel ? `${text} · ${info.stageLabel}` : text
}
