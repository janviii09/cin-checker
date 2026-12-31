import type { CinCheck, DecodedCin, FieldName } from './api'
import { type Part, splitCin } from './shape'

/** Uses the server's result for each part when there is one. */
export function partsFor(input: string, result: CinCheck | null): Part[] {
  return splitCin(input).map((part) => {
    const checked = result?.fields.find((f) => f.field === part.spec.field)
    return checked ? { ...part, value: checked.value, state: checked.status } : part
  })
}

/** The CIN in 21 cells. Decorative: the table below says the same in words. */
export function CinStrip({ parts }: { parts: Part[] }) {
  return (
    <div className="strip" aria-hidden="true">
      {parts.map(({ spec, value, state }) => (
        <div key={spec.field} className="strip-part" data-state={state}>
          {Array.from({ length: spec.end - spec.start }, (_, i) => (
            <span key={i} className="strip-cell" data-wrong={!spec.allowed.test(value[i] ?? '')}>
              {value[i]}
            </span>
          ))}
        </div>
      ))}
    </div>
  )
}

/** Shorter than the server's message, which the result already shows in full. */
function problem({ spec, value, state }: Part, message: string | null): string | null {
  if (state === 'warning') return 'Not in our list of codes'
  if (state !== 'error') return null
  const rightShape = value.length === spec.end - spec.start && spec.allowed.test(value)
  return rightShape ? message : `Should be ${spec.expected}`
}

function meaning(field: FieldName, decoded: DecodedCin): string | number | null {
  switch (field) {
    case 'listing_status':
      return decoded.listing_status
    case 'nic_code':
      return decoded.nic_code && 'Industry code'
    case 'state_code':
      return decoded.state_name
    case 'year':
      return decoded.year && 'Year of registration'
    case 'company_class':
      return decoded.company_class_name
    case 'serial':
      return decoded.serial && 'Registration number'
  }
}

export function PartsTable({ parts, result }: { parts: Part[]; result: CinCheck | null }) {
  const decoded = result?.fields.length ? result.decoded : null
  return (
    <section className="parts" aria-labelledby="parts-title">
      <h2 id="parts-title">{decoded ? 'What this CIN says' : 'What a CIN contains'}</h2>
      <table>
        <thead>
          <tr>
            <th scope="col">Part</th>
            <th scope="col">Characters</th>
            <th scope="col">{decoded ? 'Meaning' : 'Should be'}</th>
          </tr>
        </thead>
        <tbody>
          {parts.map((part) => {
            const { spec, value, state } = part
            const message = result?.fields.find((f) => f.field === spec.field)?.message ?? null
            const text = decoded && (problem(part, message) ?? meaning(spec.field, decoded))
            return (
              <tr key={spec.field} data-state={decoded ? state : undefined}>
                <th scope="row">{spec.label}</th>
                <td className="parts-value">{value || '–'}</td>
                <td>{text ?? spec.expected}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </section>
  )
}
