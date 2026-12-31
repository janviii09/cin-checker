import type { CheckError, CinCheck, CompanyRecord, SourceFreshness, Verdict } from './api'
import { formatDate, formatMoment, formatRupees } from './format'

const VERDICT_NAMES: Record<Verdict, string> = {
  FOUND: 'Found',
  NOT_FOUND: 'Not found',
  INVALID_FORMAT: 'Invalid format',
  LOOKUP_UNAVAILABLE: 'Lookup unavailable',
}

export function Badge({ verdict }: { verdict: Verdict }) {
  return (
    <span className="badge" data-verdict={verdict}>
      {VERDICT_NAMES[verdict]}
    </span>
  )
}

/** What is wrong with the input, or an empty list if its format is valid. */
export function problemsOf(result: CinCheck): string[] {
  if (result.input_error) return [result.input_error.message]
  return result.fields.flatMap((f) => (f.status === 'error' && f.message ? [f.message] : []))
}

/** The source's statuses vary, so anything other than "Active" counts. */
export function isInactive(company: CompanyRecord): boolean {
  return company.status !== null && company.status.toLowerCase() !== 'active'
}

export function headline(result: CinCheck): string {
  switch (result.verdict) {
    case 'FOUND':
      return result.company?.name ?? 'The register has this CIN, but gives no name'
    case 'NOT_FOUND':
      return 'No company with this CIN in our copy of the register'
    case 'INVALID_FORMAT':
      return 'This isn’t a correctly written CIN'
    case 'LOOKUP_UNAVAILABLE':
      return 'The format is right, but we couldn’t look it up'
  }
}

export function Result({ result, onRetry }: { result: CinCheck; onRetry: () => void }) {
  return (
    <section className="result" aria-labelledby="result-title">
      <Badge verdict={result.verdict} />
      <h2 id="result-title">{headline(result)}</h2>
      <Explanation result={result} onRetry={onRetry} />
      {result.warnings.length > 0 && (
        <ul className="chips" aria-label="Warnings">
          {result.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      )}
      {result.company && <Company company={result.company} />}
      {result.source_freshness && <Freshness freshness={result.source_freshness} />}
      <p className="banner caveat" role="note">
        {result.caveat}
      </p>
    </section>
  )
}

function Explanation({ result, onRetry }: { result: CinCheck; onRetry: () => void }) {
  switch (result.verdict) {
    case 'FOUND':
      return null
    case 'NOT_FOUND':
      return <p>Check it against the company’s documents. If it matches, search for it on mca.gov.in.</p>
    case 'INVALID_FORMAT':
      return (
        <ul className="problems">
          {problemsOf(result).map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      )
    case 'LOOKUP_UNAVAILABLE':
      return (
        <>
          <p>The company register didn’t answer. This says nothing about the company itself.</p>
          <button type="button" className="secondary" onClick={onRetry}>
            Check again
          </button>
        </>
      )
  }
}

function Company({ company }: { company: CompanyRecord }) {
  const missing = <span className="missing">Not given by the source</span>
  const { status, registration_date, registered_address, authorized_capital, paid_up_capital } = company
  return (
    <dl className="company">
      <div>
        <dt>Status in the register</dt>
        <dd className={isInactive(company) ? 'inactive' : undefined}>{status ?? missing}</dd>
      </div>
      <div>
        <dt>Registered on</dt>
        <dd>{registration_date ? formatDate(registration_date) : missing}</dd>
      </div>
      <div>
        <dt>Authorised capital</dt>
        <dd>{authorized_capital ? formatRupees(authorized_capital) : missing}</dd>
      </div>
      <div>
        <dt>Paid-up capital</dt>
        <dd>{paid_up_capital ? formatRupees(paid_up_capital) : missing}</dd>
      </div>
      <div className="wide">
        <dt>Registered address</dt>
        <dd>{registered_address ?? missing}</dd>
      </div>
    </dl>
  )
}

function Freshness({ freshness }: { freshness: SourceFreshness }) {
  const { snapshot_date, fetched_at, stale } = freshness
  return (
    <p className="banner freshness" data-stale={stale}>
      {stale && <strong>This is an older saved copy, because the register didn’t answer just now. </strong>}
      {snapshot_date
        ? `Register data as of ${formatDate(snapshot_date)}. `
        : 'The source doesn’t say how old its data is. '}
      We fetched it on <time dateTime={fetched_at}>{formatMoment(fetched_at)}</time>.
    </p>
  )
}

const FAILURES = {
  network: {
    title: 'Couldn’t reach the CIN checker server',
    advice: 'Check your internet connection. If you’re running this app yourself, make sure the backend is running.',
  },
  timeout: {
    title: 'The check took too long',
    advice: 'The server didn’t answer in time. Wait a moment, then check again.',
  },
  server: {
    title: 'The server couldn’t complete the check',
    advice: 'This is a problem on the server, not with what you entered.',
  },
}

export function Failure({ error, onRetry }: { error: CheckError; onRetry: () => void }) {
  const { title, advice } = FAILURES[error.kind]
  return (
    <section className="result" aria-labelledby="result-title">
      <h2 id="result-title">{title}</h2>
      <p>{advice}</p>
      {error.requestId && <p>If it keeps happening, report this ID: {error.requestId}</p>}
      <button type="button" className="secondary" onClick={onRetry}>
        Check again
      </button>
    </section>
  )
}

export function failureTitle(error: CheckError): string {
  return FAILURES[error.kind].title
}
