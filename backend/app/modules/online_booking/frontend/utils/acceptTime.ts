/**
 * Clinic wall-clock <-> instant helpers for the accept form (#1614).
 * Reception types a date and a time as they read on the clinic's clock;
 * the API wants a timezone-aware instant.
 */

function parts(instant: Date, timeZone: string): Record<string, number> {
  const out: Record<string, number> = {}
  for (const part of new Intl.DateTimeFormat('en-US', {
    timeZone, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit'
  }).formatToParts(instant)) {
    if (part.type !== 'literal') out[part.type] = Number(part.value)
  }
  return out
}

const pad = (value: number) => String(value).padStart(2, '0')

/** `{ date: 'YYYY-MM-DD', time: 'HH:mm' }` of an instant on the clinic's clock. */
export function clinicDateTime(iso: string, timeZone: string): { date: string, time: string } {
  const p = parts(new Date(iso), timeZone)
  return { date: `${p.year}-${pad(p.month!)}-${pad(p.day!)}`, time: `${pad(p.hour!)}:${pad(p.minute!)}` }
}

/** The instant (ISO, UTC) for a date and time read on the clinic's clock; null when incomplete or invalid. */
export function clinicInstant(date: string, time: string, timeZone: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date)
  const clock = /^(\d{2}):(\d{2})$/.exec(time)
  if (!match || !clock) return null
  const wall = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]), Number(clock[1]), Number(clock[2]))
  if (Number.isNaN(wall)) return null
  // Offset of the zone near that instant; a second pass settles DST edges.
  let instant = wall
  for (let pass = 0; pass < 2; pass++) {
    const p = parts(new Date(instant), timeZone)
    instant = wall - (Date.UTC(p.year!, p.month! - 1, p.day!, p.hour!, p.minute!, p.second!) - instant)
  }
  return new Date(instant).toISOString()
}
