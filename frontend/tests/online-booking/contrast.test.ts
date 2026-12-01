import { describe, expect, it } from 'vitest'
import { accentForeground } from '#module-layers/online_booking/frontend/utils/publicBooking'

describe('booking accent contrast', () => {
  it.each([
    ['#ffffff', '#000000'],
    ['#000000', '#ffffff'],
    ['#127f83', '#ffffff']
  ])('chooses foreground for %s as %s', (background, foreground) => {
    expect(accentForeground(background)).toBe(foreground)
  })
})
