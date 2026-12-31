import { type DragEvent, useRef, useState } from 'react'
import { type BulkCheck, CheckError, checkMany, type CinCheck } from './api'
import { buildReport, type CinFile, FileProblem, MAX_FILE_KB, MAX_ROWS, readCinFile } from './csv'
import { Badge, Failure, failureTitle, isInactive, problemsOf } from './Result'

type State =
  | { step: 'choose'; problem?: string }
  | { step: 'ready' | 'loading'; file: CinFile }
  | { step: 'done'; file: CinFile; check: BulkCheck }
  | { step: 'failed'; file: CinFile; error: CheckError }

function countCins(count: number): string {
  return count === 1 ? '1 CIN' : `${count} CINs`
}

export function BulkCheckPanel() {
  const [state, setState] = useState<State>({ step: 'choose' })
  // Replaced whenever a file is chosen or a check starts, so that late answers are dropped.
  const current = useRef(new AbortController())

  function takeOver(): AbortSignal {
    current.current.abort()
    current.current = new AbortController()
    return current.current.signal
  }

  async function choose(chosen: File | undefined) {
    if (!chosen) return
    const signal = takeOver()
    let next: State
    try {
      next = { step: 'ready', file: await readCinFile(chosen) }
    } catch (error) {
      if (!(error instanceof FileProblem)) throw error
      next = { step: 'choose', problem: error.message }
    }
    if (!signal.aborted) setState(next)
  }

  async function check(file: CinFile) {
    const signal = takeOver()
    setState({ step: 'loading', file })
    try {
      const result = await checkMany(file.rows.map((row) => row.value), signal)
      if (!signal.aborted) setState({ step: 'done', file, check: result })
    } catch (error) {
      if (signal.aborted) return
      setState({
        step: 'failed',
        file,
        error: error instanceof CheckError ? error : new CheckError('server'),
      })
    }
  }

  function drop(event: DragEvent) {
    event.preventDefault()
    void choose(event.dataTransfer.files[0])
  }

  const file = state.step === 'choose' ? null : state.file
  return (
    <>
      <input
        id="file"
        type="file"
        className="visually-hidden"
        accept=".csv,text/csv"
        aria-describedby="file-limits"
        onChange={(event) => {
          void choose(event.target.files?.[0])
          // Lets the same file be chosen again after it has been corrected.
          event.target.value = ''
        }}
      />
      <label htmlFor="file" className="drop" onDragOver={(e) => e.preventDefault()} onDrop={drop}>
        <strong>{file ? file.name : 'Choose a CSV file'}</strong>
        <span id="file-limits">
          {file
            ? `${countCins(file.rows.length)}. Choose or drop another file to replace it.`
            : `Or drop it here. It needs a column named CIN, with up to ${MAX_ROWS} rows and ${MAX_FILE_KB} KB.`}
        </span>
      </label>

      <p role="status" className="visually-hidden">
        {announcement(state)}
      </p>
      {state.step === 'choose' && state.problem && (
        <p role="alert" className="file-problem">
          {state.problem}
        </p>
      )}
      {state.step === 'ready' && (
        <button type="button" className="start" onClick={() => check(state.file)}>
          Check {countCins(state.file.rows.length)}
        </button>
      )}
      {state.step === 'loading' && (
        <p className="loading">
          Checking {countCins(state.file.rows.length)} in the company register. This can take up to 30
          seconds.
        </p>
      )}
      {state.step === 'failed' && <Failure error={state.error} onRetry={() => check(state.file)} />}
      {state.step === 'done' && (
        <BulkResult file={state.file} check={state.check} onRetry={() => check(state.file)} />
      )}
    </>
  )
}

function announcement(state: State): string {
  switch (state.step) {
    case 'choose':
      return ''
    case 'ready':
      return `${state.file.name}, ${countCins(state.file.rows.length)}`
    case 'loading':
      return 'Checking'
    case 'done':
      return `Checked ${countCins(state.check.summary.total)}`
    case 'failed':
      return failureTitle(state.error)
  }
}

function download(file: CinFile, check: BulkCheck) {
  const url = URL.createObjectURL(new Blob([buildReport(file, check)], { type: 'text/csv' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'cin-report.csv'
  link.click()
  // Some browsers start the download only after this handler returns.
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

function BulkResult({
  file,
  check,
  onRetry,
}: {
  file: CinFile
  check: BulkCheck
  onRetry: () => void
}) {
  const { summary, results } = check
  return (
    <section className="result" aria-labelledby="bulk-title">
      <h2 id="bulk-title">Checked {countCins(summary.total)}</h2>
      <dl className="summary">
        <Count verdict="FOUND" count={summary.found} />
        <Count verdict="NOT_FOUND" count={summary.not_found} />
        <Count verdict="INVALID_FORMAT" count={summary.invalid_format} />
        <Count verdict="LOOKUP_UNAVAILABLE" count={summary.lookup_unavailable} />
      </dl>
      {summary.lookup_unavailable > 0 && (
        <p>
          The company register didn’t answer for {countCins(summary.lookup_unavailable)}. This says
          nothing about the companies themselves. Checking again keeps the answers already saved.
        </p>
      )}
      <div className="actions">
        <button type="button" onClick={() => download(file, check)}>
          Download report
        </button>
        {summary.lookup_unavailable > 0 && (
          <button type="button" className="secondary" onClick={onRetry}>
            Check again
          </button>
        )}
      </div>
      <p className="banner caveat" role="note">
        {results[0]?.caveat}
      </p>
      <table className="rows">
        <thead>
          <tr>
            <th scope="col">Row</th>
            <th scope="col">CIN</th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {file.rows.map(({ rowNumber, value }, index) => {
            const result = results[index]!
            return (
              <tr key={rowNumber}>
                <td>{rowNumber}</td>
                <td>
                  <code>{value || '(blank)'}</code>
                  <Details result={result} />
                </td>
                <td>
                  <Badge verdict={result.verdict} />
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </section>
  )
}

function Count({ verdict, count }: { verdict: CinCheck['verdict']; count: number }) {
  return (
    <div>
      <dt>
        <Badge verdict={verdict} />
      </dt>
      <dd>{count}</dd>
    </div>
  )
}

function Details({ result }: { result: CinCheck }) {
  const { company, source_freshness: freshness, warnings } = result
  return (
    <>
      {company && (
        <div>
          {company.name ?? 'No name given by the source'}
          {isInactive(company) && <strong className="inactive"> ({company.status})</strong>}
        </div>
      )}
      {problemsOf(result).map((problem) => (
        <div key={problem}>{problem}</div>
      ))}
      {warnings.map((warning) => (
        <div key={warning} className="warning">
          {warning}
        </div>
      ))}
      {freshness?.stale && <div className="warning">Older saved copy; the register didn’t answer.</div>}
    </>
  )
}
