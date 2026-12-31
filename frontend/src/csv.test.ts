import Papa from 'papaparse'
import { describe, expect, it } from 'vitest'
import { buildReport, MAX_FILE_KB, MAX_ROWS, readCinFile } from './csv'
import { bulkOf, checkFor, NO_DETAILS } from './testData'

const A = 'U72200DL2019PTC123456' // made up
const B = 'L72200MH1995PLC123456'

const read = (text: BlobPart, name = 'test.csv') => readCinFile(new File([text], name))
const cins = async (text: string) => (await read(text)).rows.map((row) => row.value)

describe('readCinFile', () => {
  it.each([
    ['a header', `CIN\n${A}\n${B}\n`],
    ['no header', `${A}\n${B}`],
    ['other columns', `Name,CIN No.,City\nX,${A},Delhi\nY,${B},Mumbai`],
    ['other columns and no header', `X,${A},Delhi\nY,${B},Mumbai`],
    ['semicolons and Windows line ends', `Name;cin\r\nX;${A}\r\nY;${B}\r\n`],
    ['tabs', `Name\tCIN\nX\t${A}\nY\t${B}\n`],
    ['semicolons and quoted text', `Name;CIN\n"X; Ltd";${A}\n"Y, Ltd";${B}\n`],
    ['a byte order mark', `\uFEFFCIN\n${A}\n${B}`],
    ['quoted commas and line breaks', `Name,CIN\n"X, Ltd",${A}\n"Y\nLtd",${B}`],
    ['spaces around values', `CIN\n ${A} \n${B}`],
  ])('reads a file with %s', async (_, text) => {
    expect(await cins(text)).toEqual([A, B])
  })

  it('numbers rows as a spreadsheet does, and keeps a row whose CIN is blank', async () => {
    const { rows } = await read(`Name,CIN\nX,${A}\n,\n\nY,\nZ,bad`)
    expect(rows).toEqual([
      { rowNumber: 2, value: A },
      { rowNumber: 5, value: '' },
      { rowNumber: 6, value: 'bad' },
    ])
  })

  it('treats a plain list as CINs even if the first one is badly written', async () => {
    expect(await cins(`hello\n${A}\n`)).toEqual(['hello', A])
  })

  it('accepts exactly the row limit', async () => {
    expect(await cins(`CIN\n${`${A}\n`.repeat(MAX_ROWS)}`)).toHaveLength(MAX_ROWS)
  })

  it.each([
    ['too many rows', `CIN\n${`${A}\n`.repeat(MAX_ROWS + 1)}`, /101 rows. The limit is 100/],
    ['too large a file', 'x'.repeat(MAX_FILE_KB * 1024 + 1), /larger than 256 KB/],
    ['an empty file', ' \n\n', /empty/],
    ['only a header', 'CIN\n', /no CINs under it/],
    ['no CIN column', 'Name,City\nX,Delhi', /No CIN column/],
    ['an Excel file', 'PK\u0003\u0004', /isn’t a CSV file/],
    ['a UTF-16 file', 'C\0I\0N\0', /isn’t a CSV file/],
    ['an unclosed quote', `Name,CIN\n"X,${A}`, /quotation mark/],
  ])('refuses %s', async (_, text, message) => {
    await expect(read(text)).rejects.toThrow(message)
  })
})

describe('buildReport', () => {
  const reportFor = (value: string, name: string | null = null) => {
    const file = { name: 'x.csv', rows: [{ rowNumber: 2, value }] }
    const company = { ...NO_DETAILS, name }
    return buildReport(file, bulkOf([checkFor(value, { verdict: 'FOUND', company })]))
  }
  const parse = (report: string) =>
    Papa.parse<Record<string, string>>(report.slice(1), { header: true }).data

  it.each([
    '=1+1',
    '+1',
    '-1',
    '@SUM(A1)',
    '  =1+1',
    '\t=1+1',
    '\r=1+1',
    '=HYPERLINK("http://evil.example","x")',
    '=1+1\nsecond line',
    '\uFF1D1+1',
  ])('neutralizes %j from the file and from the register', (attack) => {
    const [row] = parse(reportFor(attack, attack))
    expect(row!.input).toBe(`'${attack}`)
    expect(row!.company_name).toBe(`'${attack}`)
  })

  it('leaves ordinary text alone', () => {
    const [row] = parse(reportFor(A, 'A-1 "BEST" FOODS, LTD'))
    expect(row).toMatchObject({ row: '2', input: A, company_name: 'A-1 "BEST" FOODS, LTD' })
  })

  it('has one line per row, in order, with the caveat and a byte order mark', () => {
    const rows = [
      { rowNumber: 2, value: A },
      { rowNumber: 4, value: 'bad' },
    ]
    const input_error = { code: 'WRONG_LENGTH', message: 'Too short.' }
    const report = buildReport(
      { name: 'x.csv', rows },
      bulkOf([checkFor(A), checkFor('BAD', { verdict: 'INVALID_FORMAT', input_error })]),
    )
    expect(report.startsWith('\uFEFFrow,input,verdict')).toBe(true)
    const parsed = parse(report)
    expect(parsed.map((r) => [r.row, r.verdict, r.problems])).toEqual([
      ['2', 'NOT_FOUND', ''],
      ['4', 'INVALID_FORMAT', 'Too short.'],
    ])
    expect(parsed[0]!.caveat).toBe('Caveat from the server.')
  })
})
