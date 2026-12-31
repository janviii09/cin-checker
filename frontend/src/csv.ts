import Papa from 'papaparse'
import type { BulkCheck } from './api'
import { problemsOf } from './Result'
import { canonicalize } from './shape'

/** The backend enforces the same row limit: BULK_LIMIT in backend/models.py. */
export const MAX_ROWS = 100
export const MAX_FILE_KB = 256

export interface CinRow {
  /** As a spreadsheet numbers it, counting the header and any blank rows. */
  rowNumber: number
  value: string
}

export interface CinFile {
  name: string
  rows: CinRow[]
}

/** The message is written for the person who chose the file. */
export class FileProblem extends Error {}

const CIN_HEADERS = new Set([
  'cin',
  'cinno',
  'cinnumber',
  'companycin',
  'corporateidentificationnumber',
  'corporateidentitynumber',
])
const CIN_SHAPE = /^[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}$/

export async function readCinFile(file: File): Promise<CinFile> {
  if (file.size > MAX_FILE_KB * 1024) {
    throw new FileProblem(`This file is larger than ${MAX_FILE_KB} KB. Split it into smaller files.`)
  }
  const text = await file.text().catch(() => {
    throw new FileProblem('This file couldn’t be read. Choose it again.')
  })
  // Excel files are zip archives, which start with "PK", or an older binary format.
  if (text.startsWith('PK') || text.includes('\0')) {
    throw new FileProblem('This isn’t a CSV file. In Excel, use Save As and choose CSV UTF-8.')
  }
  return { name: file.name, rows: findCins(text) }
}

interface FilledRow {
  cells: string[]
  rowNumber: number
}

function parseWith(delimiter: string, text: string) {
  const { data, errors } = Papa.parse<string[]>(text, { delimiter })
  const filled: FilledRow[] = data
    .map((cells, index) => ({ cells, rowNumber: index + 1 }))
    .filter(({ cells }) => cells.some((cell) => cell.trim()))
  const first = filled[0]?.cells ?? []
  const header = first.findIndex((cell) =>
    CIN_HEADERS.has(cell.toLowerCase().replace(/[^a-z]/g, '')),
  )
  const column = header >= 0 ? header : first.findIndex((cell) => CIN_SHAPE.test(canonicalize(cell)))
  const badQuotes = errors.find((error) => error.type === 'Quotes')
  return { filled, column, hasHeader: header >= 0, badQuotes }
}

function findCins(text: string): CinRow[] {
  // The right delimiter is the one that gives a CIN column. Papa Parse's own guess
  // goes wrong on short files that end with a line break.
  const attempts = [',', ';', '\t', '|'].map((delimiter) => parseWith(delimiter, text))
  const { filled, column: found, hasHeader, badQuotes } =
    attempts.find((attempt) => attempt.column >= 0) ?? attempts[0]!
  if (badQuotes) {
    throw new FileProblem(`Row ${(badQuotes.row ?? 0) + 1} has a quotation mark that isn’t closed properly.`)
  }
  if (filled.length === 0) throw new FileProblem('This file is empty.')
  // A plain list needs no header, even if its first CIN is badly written.
  const column = found < 0 && filled.every(({ cells }) => cells.length === 1) ? 0 : found
  if (column < 0) {
    throw new FileProblem('No CIN column found. Add a header row and name the column CIN.')
  }

  const rows = (hasHeader ? filled.slice(1) : filled).map(({ cells, rowNumber }) => ({
    rowNumber,
    value: (cells[column] ?? '').trim(),
  }))
  if (rows.length === 0) throw new FileProblem('This file has a header but no CINs under it.')
  if (rows.length > MAX_ROWS) {
    throw new FileProblem(`This file has ${rows.length} rows. The limit is ${MAX_ROWS}, so split it into smaller files.`)
  }
  return rows
}

/**
 * Cells that a spreadsheet could run as a formula, also after leading spaces or in
 * full-width characters. Papa Parse adds a "'" before these. Its built-in pattern is
 * not used, because it misses cells that contain a line break.
 */
const FORMULA = /^\s*[=+\-@\uFF0B\uFF0D\uFF1D\uFF20]|^[\t\r\n]/

export function buildReport(file: CinFile, { results }: BulkCheck): string {
  const rows = file.rows.map(({ rowNumber, value }, index) => {
    const result = results[index]!
    const { decoded, company, source_freshness: freshness } = result
    return {
      row: rowNumber,
      input: value,
      verdict: result.verdict,
      problems: problemsOf(result).join(' '),
      warnings: result.warnings.join(' '),
      company_name: company?.name,
      company_status: company?.status,
      registration_date: company?.registration_date,
      registered_address: company?.registered_address,
      authorized_capital: company?.authorized_capital,
      paid_up_capital: company?.paid_up_capital,
      listing_status: decoded?.listing_status,
      nic_code: decoded?.nic_code,
      state: decoded?.state_name,
      year: decoded?.year,
      company_class: decoded?.company_class_name,
      serial: decoded?.serial,
      snapshot_date: freshness?.snapshot_date,
      fetched_at: freshness?.fetched_at,
      stale: freshness?.stale,
      caveat: result.caveat,
    }
  })
  // Without the byte order mark, Excel misreads any non-English letters.
  return '\uFEFF' + Papa.unparse(rows, { escapeFormulae: FORMULA })
}
