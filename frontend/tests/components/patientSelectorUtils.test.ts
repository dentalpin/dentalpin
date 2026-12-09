import { describe, expect, it } from 'vitest'
import { splitName } from '../../app/components/shared/patientSelectorUtils'

describe('splitName', () => {
  it('returns empty parts for empty / whitespace input', () => {
    expect(splitName('')).toEqual({ first: '', last: '' })
    expect(splitName('   ')).toEqual({ first: '', last: '' })
  })

  it('puts a single token into first name and leaves last empty', () => {
    expect(splitName('María')).toEqual({ first: 'María', last: '' })
  })

  it('splits a two-token name into first / last', () => {
    expect(splitName('María García')).toEqual({ first: 'María', last: 'García' })
  })

  it('keeps Spanish compound surnames in the last-name field', () => {
    expect(splitName('María García López')).toEqual({
      first: 'María',
      last: 'García López'
    })
  })

  it('collapses internal whitespace before splitting', () => {
    expect(splitName('  María   García   López ')).toEqual({
      first: 'María',
      last: 'García López'
    })
  })
})
