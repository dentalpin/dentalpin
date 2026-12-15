// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { clinicDateTime, clinicInstant } from '../../../backend/app/modules/online_booking/frontend/utils/acceptTime'

describe('accept form clinic clock', () => {
  it('reads an instant on the clinic clock', () => {
    expect(clinicDateTime('2030-01-07T09:00:00Z', 'Europe/Madrid')).toEqual({ date: '2030-01-07', time: '10:00' })
    expect(clinicDateTime('2030-07-07T22:30:00Z', 'Europe/Madrid')).toEqual({ date: '2030-07-08', time: '00:30' })
  })

  it('turns a clinic date and time into the right instant, winter and summer', () => {
    expect(clinicInstant('2030-01-08', '16:30', 'Europe/Madrid')).toBe('2030-01-08T15:30:00.000Z')
    expect(clinicInstant('2030-07-08', '16:30', 'Europe/Madrid')).toBe('2030-07-08T14:30:00.000Z')
    expect(clinicInstant('2030-01-08', '16:30', 'UTC')).toBe('2030-01-08T16:30:00.000Z')
  })

  it('round-trips and rejects incomplete input', () => {
    const iso = '2030-03-31T05:00:00.000Z'
    const { date, time } = clinicDateTime(iso, 'Europe/Madrid')
    expect(clinicInstant(date, time, 'Europe/Madrid')).toBe(iso)
    expect(clinicInstant('', '10:00', 'UTC')).toBeNull()
    expect(clinicInstant('2030-01-08', '', 'UTC')).toBeNull()
  })
})
