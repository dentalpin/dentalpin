import { describe, expect, it, vi } from 'vitest'
import {
  buildAppointmentIcs,
  buildGoogleCalendarUrl,
  downloadAppointmentIcs,
  escapeIcsText,
  foldIcsLine,
  formatIcsUtc
} from '#module-layers/online_booking/frontend/utils/appointmentCalendar'

const utf8Bytes = (value: string) => new TextEncoder().encode(value).length

function icsProperty(ics: string, name: string): string {
  const unfolded = ics.replace(/\r\n /g, '')
  const line = unfolded.split('\r\n').find(item => item.startsWith(`${name}:`))
  if (line === undefined) throw new Error(`Missing property ${name}`)
  return line.slice(name.length + 1)
}

describe('appointmentCalendar utilities', () => {
  const fixedNow = new Date('2027-01-10T08:15:00Z')

  it('produces valid RFC 5545 CRLF output with UTC Z timestamps and stable UID', () => {
    const ics = buildAppointmentIcs({
      uid: '11111111-2222-3333-4444-555555555555@dentalpin.com',
      summary: 'Cita · Clínica Dental Ejemplo',
      // Offset timestamp must convert to UTC regardless of browser TZ (e.g. Pacific/Kiritimati).
      startTime: '2027-01-12T10:30:00+01:00',
      endTime: '2027-01-12T11:00:00+01:00',
      location: 'Clínica Dental Ejemplo, Calle Mayor 12, Madrid, 28001',
      phone: '+34 910 000 000',
      now: fixedNow
    })

    expect(ics.startsWith('BEGIN:VCALENDAR\r\n')).toBe(true)
    expect(ics.endsWith('END:VCALENDAR\r\n')).toBe(true)
    // No bare LF anywhere.
    expect(ics.replace(/\r\n/g, '')).not.toContain('\n')
    expect(icsProperty(ics, 'VERSION')).toBe('2.0')
    expect(icsProperty(ics, 'METHOD')).toBe('PUBLISH')
    expect(icsProperty(ics, 'UID')).toBe('11111111-2222-3333-4444-555555555555@dentalpin.com')
    expect(icsProperty(ics, 'DTSTAMP')).toBe('20270110T081500Z')
    expect(icsProperty(ics, 'DTSTART')).toBe('20270112T093000Z')
    expect(icsProperty(ics, 'DTEND')).toBe('20270112T100000Z')
    expect(icsProperty(ics, 'SUMMARY')).toBe('Cita · Clínica Dental Ejemplo')
    expect(icsProperty(ics, 'LOCATION')).toBe('Clínica Dental Ejemplo\\, Calle Mayor 12\\, Madrid\\, 28001')
    expect(icsProperty(ics, 'DESCRIPTION')).toBe('Clínica Dental Ejemplo\\, Calle Mayor 12\\, Madrid\\, 28001\\n+34 910 000 000')
    expect(icsProperty(ics, 'STATUS')).toBe('CONFIRMED')
  })

  it('escapes backslashes, semicolons, commas and line breaks per RFC 5545', () => {
    expect(escapeIcsText('Acme, S.L.; Floor 2\\B\r\nLine 2\nLine 3')).toBe(
      'Acme\\, S.L.\\; Floor 2\\\\B\\nLine 2\\nLine 3'
    )
  })

  it('folds long lines at 75 UTF-8 octets without splitting multi-byte characters', () => {
    const longClinic = `Clínica Dental ${'É'.repeat(45)} · அపాయింట్‌మెంట్`
    const ics = buildAppointmentIcs({
      uid: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee@dentalpin.com',
      summary: `Cita · ${longClinic}`,
      startTime: '2027-07-02T11:00:00+02:00',
      endTime: '2027-07-02T11:45:00+02:00',
      location: `${longClinic}, Calle 1, 2; 3\r\nPlanta 4, Ciudad`,
      phone: '+34 900 000 000',
      now: fixedNow
    })

    const rawLines = ics.split('\r\n')
    for (const line of rawLines) {
      expect(utf8Bytes(line)).toBeLessThanOrEqual(75)
      // Ensure no replacement character from broken UTF-8 sequences.
      expect(line).not.toContain('\uFFFD')
    }
    expect(ics).toContain('\r\n ')
    expect(icsProperty(ics, 'SUMMARY')).toBe(`Cita · ${longClinic}`)
    expect(foldIcsLine('SHORT:LINE')).toEqual(['SHORT:LINE'])
  })

  it('builds a Google Calendar URL with the exact same UTC interval and clinic details', () => {
    const url = buildGoogleCalendarUrl({
      summary: 'Cita · Clínica Dental Ejemplo',
      startTime: '2027-01-12T10:30:00+01:00',
      endTime: '2027-01-12T11:00:00+01:00',
      location: 'Clínica Dental Ejemplo, Calle Mayor 12, Madrid, 28001',
      phone: '+34 910 000 000'
    })

    const parsed = new URL(url)
    expect(parsed.origin).toBe('https://calendar.google.com')
    expect(parsed.pathname).toBe('/calendar/render')
    expect(parsed.searchParams.get('action')).toBe('TEMPLATE')
    expect(parsed.searchParams.get('text')).toBe('Cita · Clínica Dental Ejemplo')
    expect(parsed.searchParams.get('dates')).toBe('20270112T093000Z/20270112T100000Z')
    expect(parsed.searchParams.get('location')).toBe('Clínica Dental Ejemplo, Calle Mayor 12, Madrid, 28001')
    expect(parsed.searchParams.get('details')).toBe('Clínica Dental Ejemplo, Calle Mayor 12, Madrid, 28001\n+34 910 000 000')
    expect(url).toContain('dates=20270112T093000Z/20270112T100000Z')
  })

  it('omits phone cleanly when absent and rejects invalid timestamps', () => {
    const ics = buildAppointmentIcs({
      uid: '22222222-2222-3333-4444-555555555555@dentalpin.com',
      summary: 'Appointment · Synthetic Clinic',
      startTime: '2027-03-08T09:30:00Z',
      endTime: '2027-03-08T10:00:00Z',
      location: 'Synthetic Clinic',
      phone: null,
      now: fixedNow
    })
    expect(icsProperty(ics, 'DESCRIPTION')).toBe('Synthetic Clinic')
    expect(() => formatIcsUtc('not-a-date')).toThrow(RangeError)
  })

  it('triggers a local blob download for .ics content', () => {
    vi.useFakeTimers()
    const createObjectURL = vi.fn(() => 'blob:synthetic-ics')
    const revokeObjectURL = vi.fn()
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const originalCreate = URL.createObjectURL
    const originalRevoke = URL.revokeObjectURL
    URL.createObjectURL = createObjectURL
    URL.revokeObjectURL = revokeObjectURL

    try {
      downloadAppointmentIcs('BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n')
      expect(createObjectURL).toHaveBeenCalledTimes(1)
      const blob = createObjectURL.mock.calls[0]![0] as Blob
      expect(blob.type).toBe('text/calendar;charset=utf-8')
      expect(clickSpy).toHaveBeenCalledTimes(1)
      vi.runAllTimers()
      expect(revokeObjectURL).toHaveBeenCalledWith('blob:synthetic-ics')
    } finally {
      URL.createObjectURL = originalCreate
      URL.revokeObjectURL = originalRevoke
      clickSpy.mockRestore()
      vi.useRealTimers()
    }
  })
})
