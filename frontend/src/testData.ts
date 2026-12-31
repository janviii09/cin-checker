import type { CinCheck } from './api'

/** A valid CIN with no record, for tests to change. */
export function checkFor(cin: string, changes: Partial<CinCheck> = {}): CinCheck {
  return {
    cin,
    verdict: 'NOT_FOUND',
    input_error: null,
    fields: [],
    decoded: null,
    warnings: [],
    company: null,
    source_freshness: null,
    caveat: 'Caveat from the server.',
    ...changes,
  }
}

export const NO_DETAILS = {
  name: null,
  status: null,
  registration_date: null,
  registered_address: null,
  authorized_capital: null,
  paid_up_capital: null,
}

export function bulkOf(results: CinCheck[]) {
  const count = (verdict: CinCheck['verdict']) => results.filter((r) => r.verdict === verdict).length
  return {
    summary: {
      total: results.length,
      found: count('FOUND'),
      not_found: count('NOT_FOUND'),
      invalid_format: count('INVALID_FORMAT'),
      lookup_unavailable: count('LOOKUP_UNAVAILABLE'),
    },
    results,
  }
}
