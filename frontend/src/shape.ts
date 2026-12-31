/**
 * A quick look at the shape while typing. It is only a hint: it never blocks a
 * check, and the backend decides what is valid.
 */

import type { FieldName } from './api'

export interface PartSpec {
  field: FieldName
  label: string
  start: number
  end: number
  allowed: RegExp
  expected: string
}

/** Labels match the backend's, because its messages use them. */
export const PARTS: PartSpec[] = [
  { field: 'listing_status', label: 'Listing status', start: 0, end: 1, allowed: /^[LU]*$/, expected: 'L (listed) or U (unlisted)' },
  { field: 'nic_code', label: 'NIC code', start: 1, end: 6, allowed: /^[0-9]*$/, expected: '5 digits' },
  { field: 'state_code', label: 'State code', start: 6, end: 8, allowed: /^[A-Z]*$/, expected: '2 letters' },
  { field: 'year', label: 'Year', start: 8, end: 12, allowed: /^[0-9]*$/, expected: '4 digits' },
  { field: 'company_class', label: 'Company class', start: 12, end: 15, allowed: /^[A-Z]*$/, expected: '3 letters' },
  { field: 'serial', label: 'Serial number', start: 15, end: 21, allowed: /^[0-9]*$/, expected: '6 digits' },
]

export const CIN_LENGTH = 21

export type PartState = 'empty' | 'ok' | 'warning' | 'error'

export interface Part {
  spec: PartSpec
  value: string
  state: PartState
}

export function canonicalize(raw: string): string {
  return raw.trim().toUpperCase()
}

export function splitCin(raw: string): Part[] {
  const cin = canonicalize(raw)
  return PARTS.map((spec) => {
    const value = cin.slice(spec.start, spec.end)
    const state = !value ? 'empty' : spec.allowed.test(value) ? 'ok' : 'error'
    return { spec, value, state }
  })
}

export interface Hint {
  tone: 'neutral' | 'good' | 'problem'
  text: string
}

export function shapeHint(raw: string): Hint {
  const cin = canonicalize(raw)
  if (!cin) {
    return { tone: 'neutral', text: 'You can find it on the company’s letterhead or invoices.' }
  }
  if (/^[A-Z]{3}[ -]?[0-9]{4}$/.test(cin)) {
    return { tone: 'problem', text: 'This looks like an LLPIN, which LLPs have instead of a CIN.' }
  }
  if (/[\s-]/.test(cin)) {
    return { tone: 'problem', text: 'Remove the spaces or hyphens inside it.' }
  }
  const wrong = splitCin(cin).find((part) => part.state === 'error')
  if (wrong) {
    const text = `${wrong.spec.label} should be ${wrong.spec.expected}.`
    const letterO = wrong.spec.expected.endsWith('digits') && wrong.value.includes('O')
    return { tone: 'problem', text: letterO ? `${text} Is that a letter O instead of a zero?` : text }
  }
  if (cin.length > CIN_LENGTH) {
    return { tone: 'problem', text: `This has ${cin.length} characters. A CIN has ${CIN_LENGTH}.` }
  }
  if (cin.length < CIN_LENGTH) {
    return { tone: 'neutral', text: `${cin.length} of ${CIN_LENGTH} characters` }
  }
  return { tone: 'good', text: 'The shape looks right. Check it to look for the company.' }
}
