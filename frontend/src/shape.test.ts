import { describe, expect, it } from 'vitest'
import { CIN_LENGTH, PARTS, shapeHint, splitCin } from './shape'

const VALID = 'U72200DL2019PTC123456' // made up

describe('shapeHint', () => {
  it.each([
    ['', 'neutral', 'letterhead'],
    ['u72200dl', 'neutral', '8 of 21'],
    [` ${VALID.toLowerCase()} `, 'good', 'looks right'],
    ['X', 'problem', 'Listing status should be L (listed) or U (unlisted).'],
    ['U72200DL2O', 'problem', 'letter O'],
    ['U72200DL20X', 'problem', 'Year should be 4 digits.'],
    ['U72200 DL', 'problem', 'spaces or hyphens'],
    ['AAB-1234', 'problem', 'LLPIN'],
    [`${VALID}78`, 'problem', '23 characters'],
  ])('%j is %s', (raw, tone, text) => {
    const hint = shapeHint(raw)
    expect(hint.tone).toBe(tone)
    expect(hint.text).toContain(text)
  })

  it('never complains while a valid CIN is being typed', () => {
    for (let i = 1; i < VALID.length; i++) {
      expect(shapeHint(VALID.slice(0, i)).tone).toBe('neutral')
    }
  })
})

it('splits a CIN into parts that cover all 21 characters', () => {
  expect(splitCin(VALID).map((part) => part.value).join('')).toBe(VALID)
  expect(PARTS.at(-1)!.end).toBe(CIN_LENGTH)
})
