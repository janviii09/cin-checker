/** Types mirror backend/models.py. */

export type Verdict = 'INVALID_FORMAT' | 'FOUND' | 'NOT_FOUND' | 'LOOKUP_UNAVAILABLE'

export type FieldName =
  | 'listing_status'
  | 'nic_code'
  | 'state_code'
  | 'year'
  | 'company_class'
  | 'serial'

export interface FieldDiagnostic {
  field: FieldName
  value: string
  status: 'ok' | 'warning' | 'error'
  message: string | null
}

export interface DecodedCin {
  listing_status: string | null
  nic_code: string | null
  state_code: string | null
  state_name: string | null
  year: number | null
  company_class: string | null
  company_class_name: string | null
  serial: string | null
}

export interface CompanyRecord {
  name: string | null
  status: string | null
  registration_date: string | null
  registered_address: string | null
  authorized_capital: string | null
  paid_up_capital: string | null
}

export interface SourceFreshness {
  snapshot_date: string | null
  fetched_at: string
  stale: boolean
}

export interface CinCheck {
  cin: string
  verdict: Verdict
  input_error: { code: string; message: string } | null
  fields: FieldDiagnostic[]
  decoded: DecodedCin | null
  warnings: string[]
  company: CompanyRecord | null
  source_freshness: SourceFreshness | null
  caveat: string
}

export class CheckError extends Error {
  constructor(
    readonly kind: 'network' | 'timeout' | 'server',
    readonly requestId: string | null = null,
  ) {
    super(kind)
  }
}

const API_URL = (import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000').replace(/\/$/, '')

// The backend gives up on the registry after 10 seconds, so allow a little more.
const TIMEOUT_MS = 15_000

/** Throws CheckError, or the abort reason if `signal` was aborted. */
export async function checkCin(cin: string, signal: AbortSignal): Promise<CinCheck> {
  let requestId: string | null = null
  try {
    const response = await fetch(`${API_URL}/cin/${encodeURIComponent(cin)}`, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(TIMEOUT_MS)]),
    })
    requestId = response.headers.get('X-Request-ID')
    if (!response.ok) throw new CheckError('server', requestId)
    return await response.json()
  } catch (error) {
    if (signal.aborted || error instanceof CheckError) throw error
    // Not `instanceof Error`: a DOMException may come from another realm.
    const name = (error as Partial<Error> | undefined)?.name
    if (name === 'TimeoutError') throw new CheckError('timeout')
    // The server answered, but not with JSON.
    if (name === 'SyntaxError') throw new CheckError('server', requestId)
    throw new CheckError('network')
  }
}
