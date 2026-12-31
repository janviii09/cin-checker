import { useState } from 'react'
import { BulkCheckPanel } from './BulkCheckPanel'
import { SingleCheck } from './SingleCheck'

export function App() {
  const [mode, setMode] = useState<'one' | 'file'>('one')
  return (
    <main>
      <header>
        <h1>Check a company’s CIN</h1>
        <p>
          Every company registered in India has a Corporate Identification Number. See what one
          says, and look it up in the company register.
        </p>
        <p className="llp-note">
          Limited Liability Partnerships (LLPs) have an LLPIN instead of a CIN, so they can’t be
          checked here.
        </p>
      </header>
      <nav aria-label="What to check">
        <button type="button" aria-pressed={mode === 'one'} onClick={() => setMode('one')}>
          One CIN
        </button>
        <button type="button" aria-pressed={mode === 'file'} onClick={() => setMode('file')}>
          CSV file
        </button>
      </nav>
      {/* Both stay mounted, so switching does not lose a result. */}
      <div hidden={mode !== 'one'}>
        <SingleCheck />
      </div>
      <div hidden={mode !== 'file'}>
        <BulkCheckPanel />
      </div>
    </main>
  )
}
