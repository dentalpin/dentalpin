/**
 * Browser-side calendar helpers for the public manage page (#1949).
 *
 * Generates an RFC 5545 single-VEVENT `.ics` document and a Google Calendar
 * template URL using only the clinic name, address and phone — never clinical
 * or patient data. Mirrors `backend/app/modules/agenda/ics.py` (CRLF endings,
 * 75-octet UTF-8 line folding, text escaping, UTC `...Z` timestamps and the
 * same appointment UID).
 */

export const ICS_PRODID = '-//DentalPin//Agenda//EN'
export const ICS_FILENAME = 'appointment.ics'

export interface AppointmentCalendarInput {
  uid: string
  summary: string
  startTime: string
  endTime: string
  location: string
  phone?: string | null
  now?: Date
}

const utf8Encoder = new TextEncoder()
const utf8Decoder = new TextDecoder()

/** Format an ISO timestamp or Date as an RFC 5545 UTC timestamp (`YYYYMMDDTHHMMSSZ`). */
export function formatIcsUtc(value: string | Date): string {
  const date = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(date.getTime())) {
    throw new RangeError(`Invalid calendar timestamp: ${String(value)}`)
  }
  const pad = (n: number) => String(n).padStart(2, '0')
  return (
    `${date.getUTCFullYear()}`
    + `${pad(date.getUTCMonth() + 1)}`
    + `${pad(date.getUTCDate())}`
    + `T${pad(date.getUTCHours())}`
    + `${pad(date.getUTCMinutes())}`
    + `${pad(date.getUTCSeconds())}Z`
  )
}

/** Escape a TEXT value per RFC 5545 §3.3.11. */
export function escapeIcsText(value: string): string {
  return value
    .replace(/\\/g, '\\\\')
    .replace(/;/g, '\\;')
    .replace(/,/g, '\\,')
    .replace(/\r\n/g, '\\n')
    .replace(/\r/g, '\\n')
    .replace(/\n/g, '\\n')
}

/** Fold a content line at 75 UTF-8 octets without splitting multi-byte code points. */
export function foldIcsLine(line: string): string[] {
  const encoded = utf8Encoder.encode(line)
  if (encoded.length <= 75) return [line]
  const out: string[] = []
  let offset = 0
  let first = true
  while (offset < encoded.length) {
    // Continuation lines lose one octet to the leading space.
    let limit = first ? 75 : 74
    if (offset + limit < encoded.length) {
      while (limit > 0 && (encoded[offset + limit]! & 0xc0) === 0x80) {
        limit -= 1
      }
    } else {
      limit = encoded.length - offset
    }
    const chunk = encoded.subarray(offset, offset + limit)
    out.push((first ? '' : ' ') + utf8Decoder.decode(chunk))
    offset += limit
    first = false
  }
  return out
}

function calendarDetails(location: string, phone?: string | null): string {
  return [location.trim(), phone?.trim() || ''].filter(Boolean).join('\n')
}

/** Build a CRLF-terminated RFC 5545 `.ics` file for a single confirmed appointment. */
export function buildAppointmentIcs(input: AppointmentCalendarInput): string {
  const stamp = formatIcsUtc(input.now ?? new Date())
  const location = input.location.trim()
  const details = calendarDetails(location, input.phone)
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    `PRODID:${ICS_PRODID}`,
    'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH',
    'BEGIN:VEVENT',
    `UID:${input.uid}`,
    `DTSTAMP:${stamp}`,
    `DTSTART:${formatIcsUtc(input.startTime)}`,
    `DTEND:${formatIcsUtc(input.endTime)}`,
    `SUMMARY:${escapeIcsText(input.summary)}`
  ]
  if (details) {
    lines.push(`DESCRIPTION:${escapeIcsText(details)}`)
  }
  if (location) {
    lines.push(`LOCATION:${escapeIcsText(location)}`)
  }
  lines.push('STATUS:CONFIRMED', 'END:VEVENT', 'END:VCALENDAR')

  const folded: string[] = []
  for (const line of lines) {
    folded.push(...foldIcsLine(line))
  }
  return `${folded.join('\r\n')}\r\n`
}

/** Build a Google Calendar template URL matching the `.ics` fields. */
export function buildGoogleCalendarUrl(input: Omit<AppointmentCalendarInput, 'uid' | 'now'>): string {
  const location = input.location.trim()
  const details = calendarDetails(location, input.phone)
  const params = new URLSearchParams({
    action: 'TEMPLATE',
    text: input.summary,
    dates: `${formatIcsUtc(input.startTime)}/${formatIcsUtc(input.endTime)}`,
    location,
    details
  })
  return `https://calendar.google.com/calendar/render?${params.toString().replace(/%2F/g, '/')}`
}

/** Trigger a local browser download for an `.ics` string without any server roundtrip. */
export function downloadAppointmentIcs(content: string, filename: string = ICS_FILENAME): void {
  const blob = new Blob([content], { type: 'text/calendar;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.rel = 'noopener'
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
