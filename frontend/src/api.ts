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

export interface BulkSummary {
  total: number
  found: number
  not_found: number
  invalid_format: number
  lookup_unavailable: number
}

export interface BulkCheck {
  summary: BulkSummary
  /** One per CIN sent, in the same order. */
  results: CinCheck[]
}

export class CheckError extends Error {
  constructor(
    readonly kind: 'network' | 'timeout' | 'server',
    readonly requestId: string | null = null,
  ) {
    super(kind)
  }
}

// A production build is served by the backend itself, so it uses the same address.
const DEFAULT_API_URL = import.meta.env.DEV ? 'http://127.0.0.1:8000' : ''
const API_URL = (import.meta.env.VITE_API_URL ?? DEFAULT_API_URL).replace(/\/$/, '')

// The backend gives up after 10 seconds for one CIN and 30 for a file, so allow a
// little more than that.
const SINGLE_TIMEOUT_MS = 15_000
const BULK_TIMEOUT_MS = 40_000

export function checkCin(cin: string, signal: AbortSignal): Promise<CinCheck> {
  return request(`/cin/${encodeURIComponent(cin)}`, {}, SINGLE_TIMEOUT_MS, signal)
}

export function checkMany(cins: string[], signal: AbortSignal): Promise<BulkCheck> {
  const options = {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cins }),
  }
  return request('/cin/bulk', options, BULK_TIMEOUT_MS, signal)
}

/** Throws CheckError, or the abort reason if `signal` was aborted. */
async function request<T>(
  path: string,
  options: RequestInit,
  timeoutMs: number,
  signal: AbortSignal,
): Promise<T> {
  let requestId: string | null = null
  let timedOut = false
  // AbortSignal.any would be shorter, but iPhones before iOS 17.4 do not have it.
  const controller = new AbortController()
  const abort = () => controller.abort()
  signal.addEventListener('abort', abort)
  const timer = setTimeout(() => {
    timedOut = true
    abort()
  }, timeoutMs)
  try {
    const response = await fetch(API_URL + path, { ...options, signal: controller.signal })
    requestId = response.headers.get('X-Request-ID')
    if (!response.ok) throw new CheckError('server', requestId)
    return await response.json()
  } catch (error) {
    if (signal.aborted || error instanceof CheckError) throw error
    if (timedOut) throw new CheckError('timeout')
    // The server answered, but not with JSON.
    if (error instanceof SyntaxError) throw new CheckError('server', requestId)
    throw new CheckError('network')
  } finally {
    clearTimeout(timer)
    signal.removeEventListener('abort', abort)
  }
}
