import { type SubmitEvent, useRef, useState } from 'react'
import { CheckError, checkCin, type CinCheck } from './api'
import { CinStrip, PartsTable, partsFor } from './CinParts'
import { Failure, Result, failureTitle, headline } from './Result'
import { canonicalize, shapeHint } from './shape'

type Lookup =
  | { state: 'idle' }
  | { state: 'loading' }
  | { state: 'done'; result: CinCheck }
  | { state: 'failed'; error: CheckError }

export function App() {
  const [input, setInput] = useState('')
  const [lookup, setLookup] = useState<Lookup>({ state: 'idle' })
  const inputRef = useRef<HTMLInputElement>(null)
  const inFlight = useRef<AbortController | null>(null)

  const result = lookup.state === 'done' ? lookup.result : null
  const parts = partsFor(input, result)
  const hint = lookup.state === 'idle' ? shapeHint(input) : null

  function edit(value: string) {
    // A result left on screen could be mistaken for one about the new text.
    inFlight.current?.abort()
    setInput(value)
    setLookup({ state: 'idle' })
  }

  async function check() {
    const cin = canonicalize(input)
    if (!cin) {
      inputRef.current?.focus()
      return
    }
    inFlight.current?.abort()
    const controller = new AbortController()
    inFlight.current = controller
    setLookup({ state: 'loading' })
    try {
      const checked = await checkCin(cin, controller.signal)
      if (!controller.signal.aborted) setLookup({ state: 'done', result: checked })
    } catch (error) {
      if (controller.signal.aborted) return
      setLookup({
        state: 'failed',
        error: error instanceof CheckError ? error : new CheckError('server'),
      })
    }
  }

  function submit(event: SubmitEvent) {
    event.preventDefault()
    if (lookup.state !== 'loading') void check()
  }

  return (
    <main>
      <header>
        <h1>Check a company’s CIN</h1>
        <p>
          Every company registered in India has a Corporate Identification Number. See what one
          says, and look it up in the company register.
        </p>
      </header>

      <form onSubmit={submit}>
        <label htmlFor="cin">CIN</label>
        <div className="search">
          <input
            id="cin"
            ref={inputRef}
            value={input}
            onChange={(event) => edit(event.target.value)}
            aria-describedby="hint"
            autoCapitalize="characters"
            autoComplete="off"
            autoCorrect="off"
            spellCheck={false}
          />
          <button type="submit" aria-disabled={lookup.state === 'loading'}>
            {lookup.state === 'loading' ? 'Checking…' : 'Check CIN'}
          </button>
        </div>
        <p id="hint" className="hint" data-tone={hint?.tone}>
          {hint?.text}
        </p>
      </form>

      <CinStrip parts={parts} />

      <p role="status" className="visually-hidden">
        {announcement(lookup)}
      </p>
      {lookup.state === 'loading' && (
        <p className="loading">Looking in the company register. This can take up to 10 seconds.</p>
      )}
      {lookup.state === 'done' && <Result result={lookup.result} onRetry={check} />}
      {lookup.state === 'failed' && <Failure error={lookup.error} onRetry={check} />}

      <PartsTable parts={parts} result={result} />
    </main>
  )
}

function announcement(lookup: Lookup): string {
  switch (lookup.state) {
    case 'idle':
      return ''
    case 'loading':
      return 'Checking'
    case 'done':
      return headline(lookup.result)
    case 'failed':
      return failureTitle(lookup.error)
  }
}
