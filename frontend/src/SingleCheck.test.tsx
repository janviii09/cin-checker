import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { CinCheck, FieldDiagnostic, FieldName } from './api'
import { SingleCheck } from './SingleCheck'
import { splitCin } from './shape'

const VALID = 'U72200DL2019PTC123456' // made up
const CAVEAT = 'Caveat from the server.'

function fieldsOf(cin: string, changes: Partial<Record<FieldName, Partial<FieldDiagnostic>>> = {}) {
  return splitCin(cin).map(({ spec, value }) => ({
    field: spec.field,
    value,
    status: 'ok' as const,
    message: null,
    ...changes[spec.field],
  }))
}

function checkOf(changes: Partial<CinCheck>): CinCheck {
  return {
    cin: VALID,
    verdict: 'FOUND',
    input_error: null,
    fields: fieldsOf(VALID),
    decoded: {
      listing_status: 'Unlisted',
      nic_code: '72200',
      state_code: 'DL',
      state_name: 'Delhi',
      year: 2019,
      company_class: 'PTC',
      company_class_name: 'Private limited company',
      serial: '123456',
    },
    warnings: [],
    company: null,
    source_freshness: null,
    caveat: CAVEAT,
    ...changes,
  }
}

const FRESHNESS = { snapshot_date: '2026-10-13', fetched_at: '2026-12-31T12:00:00Z', stale: false }
const COMPANY = {
  name: 'TEST FIXTURE PRIVATE LIMITED',
  status: 'Active',
  registration_date: '2019-04-01',
  registered_address: '1 TEST ROAD, New Delhi',
  authorized_capital: '500000.00',
  paid_up_capital: null,
}

const fetchMock = vi.fn<typeof fetch>()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup()
  fetchMock.mockReset()
  vi.unstubAllGlobals()
})

function reply(check: CinCheck) {
  fetchMock.mockImplementation(async () => Response.json(check))
}

async function submit(text = VALID) {
  const user = userEvent.setup()
  render(<SingleCheck />)
  await user.type(screen.getByLabelText('CIN'), text)
  await user.click(screen.getByRole('button', { name: 'Check CIN' }))
  return user
}

const resultHeading = (name: string | RegExp) => screen.findByRole('heading', { name })

it('starts by explaining the six parts, without a request', () => {
  render(<SingleCheck />)
  expect(screen.getByRole('heading', { name: 'What a CIN contains' })).toBeTruthy()
  expect(screen.getAllByRole('row')).toHaveLength(7)
  expect(fetchMock).not.toHaveBeenCalled()
})

it('focuses the input when submitted empty', async () => {
  const user = userEvent.setup()
  render(<SingleCheck />)
  await user.click(screen.getByRole('button', { name: 'Check CIN' }))
  expect(document.activeElement).toBe(screen.getByLabelText('CIN'))
  expect(fetchMock).not.toHaveBeenCalled()
})

it('shows a found company, its parts, the dates and the caveat', async () => {
  reply(checkOf({ company: COMPANY, source_freshness: FRESHNESS }))
  await submit(` ${VALID.toLowerCase()} `)
  await resultHeading('TEST FIXTURE PRIVATE LIMITED')
  expect(String(fetchMock.mock.calls[0]![0])).toBe(`http://127.0.0.1:8000/cin/${VALID}`)
  expect(screen.getByText('Found')).toBeTruthy()
  expect(screen.getByText('₹5,00,000')).toBeTruthy()
  expect(screen.getByText('1 April 2019')).toBeTruthy()
  expect(screen.getByText('Not given by the source')).toBeTruthy()
  expect(screen.getByText(/Register data as of 13 October 2026/)).toBeTruthy()
  expect(screen.queryByText(/older saved copy/)).toBeNull()
  expect(screen.getByRole('note').textContent).toBe(CAVEAT)
  const table = screen.getByRole('table')
  expect(within(table).getByRole('row', { name: /State code DL Delhi/ })).toBeTruthy()
  expect(within(table).getByRole('row', { name: /Company class PTC Private limited company/ })).toBeTruthy()
})

it('says so when the data is stale or undated', async () => {
  reply(checkOf({ company: COMPANY, source_freshness: { ...FRESHNESS, snapshot_date: null, stale: true } }))
  await submit()
  expect(await screen.findByText(/older saved copy/)).toBeTruthy()
  expect(screen.getByText(/doesn’t say how old its data is/)).toBeTruthy()
})

it('marks a company that is not active', async () => {
  reply(checkOf({ company: { ...COMPANY, status: 'Strike Off' }, source_freshness: FRESHNESS }))
  await submit()
  expect((await screen.findByText('Strike Off')).className).toBe('inactive')
})

it('shows not found without calling the company fake', async () => {
  reply(checkOf({ verdict: 'NOT_FOUND', source_freshness: FRESHNESS }))
  await submit()
  await resultHeading(/No company with this CIN in our copy/)
  expect(screen.getByText('Not found')).toBeTruthy()
  expect(screen.getByRole('note').textContent).toBe(CAVEAT)
})

it('still sends a badly shaped CIN, then shows what the server found wrong', async () => {
  const bad = 'U72200DL2O19PTC123456'
  const message = "Year must be 4 digits, but got '2O19'."
  reply(
    checkOf({
      cin: bad,
      verdict: 'INVALID_FORMAT',
      fields: fieldsOf(bad, { year: { status: 'error', message } }),
      decoded: { ...checkOf({}).decoded!, year: null },
    }),
  )
  await submit(bad)
  await resultHeading('This isn’t a correctly written CIN')
  expect(screen.getByText('Invalid format')).toBeTruthy()
  expect(screen.getByText(message)).toBeTruthy()
  expect(screen.getByRole('row', { name: 'Year 2O19 Should be 4 digits' })).toBeTruthy()
  expect(screen.getByRole('row', { name: /State code DL Delhi/ })).toBeTruthy()
})

it('explains a year in the future in the table too', async () => {
  const bad = 'U72200DL2030PTC123456'
  const message = 'Year 2030 is in the future.'
  const fields = fieldsOf(bad, { year: { status: 'error', message } })
  reply(checkOf({ cin: bad, verdict: 'INVALID_FORMAT', fields }))
  await submit(bad)
  expect(await screen.findByRole('row', { name: `Year 2030 ${message}` })).toBeTruthy()
})

it('shows a problem with the whole input', async () => {
  const input_error = { code: 'WRONG_LENGTH', message: 'A CIN has 21 characters; this has 5.' }
  reply(checkOf({ cin: 'HELLO', verdict: 'INVALID_FORMAT', input_error, fields: [], decoded: null }))
  await submit('hello')
  expect(await screen.findByText(input_error.message)).toBeTruthy()
  expect(screen.getByRole('heading', { name: 'What a CIN contains' })).toBeTruthy()
})

it('shows each warning as a chip', async () => {
  reply(checkOf({ warnings: ['State code is unknown.', 'Company type is unknown.'] }))
  await submit()
  const chips = await screen.findByRole('list', { name: 'Warnings' })
  expect(within(chips).getAllByRole('listitem')).toHaveLength(2)
})

it('keeps the decoded parts when the lookup is unavailable, and can check again', async () => {
  reply(checkOf({ verdict: 'LOOKUP_UNAVAILABLE' }))
  const user = await submit()
  await resultHeading(/couldn’t look it up/)
  expect(screen.getByText('Lookup unavailable')).toBeTruthy()
  expect(screen.getByRole('row', { name: /State code DL Delhi/ })).toBeTruthy()
  reply(checkOf({ company: COMPANY, source_freshness: FRESHNESS }))
  await user.click(screen.getByRole('button', { name: 'Check again' }))
  await resultHeading('TEST FIXTURE PRIVATE LIMITED')
})

it('shows loading and ignores a second submit', async () => {
  fetchMock.mockImplementation(() => new Promise(() => {}))
  const user = await submit()
  expect(screen.getByText(/up to 10 seconds/)).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'Checking…' }))
  expect(fetchMock).toHaveBeenCalledTimes(1)
})

it('drops a late answer if the CIN was edited meanwhile', async () => {
  let answer!: (response: Response) => void
  fetchMock.mockImplementation(() => new Promise((resolve) => (answer = resolve)))
  const user = await submit()
  await user.type(screen.getByLabelText('CIN'), '{Backspace}')
  answer(Response.json(checkOf({ company: COMPANY })))
  await new Promise((resolve) => setTimeout(resolve, 20))
  expect(screen.queryByText('TEST FIXTURE PRIVATE LIMITED')).toBeNull()
  expect(screen.getByRole('button', { name: 'Check CIN' })).toBeTruthy()
})

it('drops the typing hint once a check starts', async () => {
  reply(checkOf({ company: COMPANY }))
  await submit()
  await resultHeading('TEST FIXTURE PRIVATE LIMITED')
  expect(screen.queryByText(/shape looks right/)).toBeNull()
})

it('clears an old result as soon as the CIN changes', async () => {
  reply(checkOf({ company: COMPANY, source_freshness: FRESHNESS }))
  const user = await submit()
  await resultHeading('TEST FIXTURE PRIVATE LIMITED')
  await user.type(screen.getByLabelText('CIN'), '{Backspace}')
  expect(screen.queryByText('TEST FIXTURE PRIVATE LIMITED')).toBeNull()
})

it.each([
  ['the network fails', () => Promise.reject(new TypeError('Failed to fetch')), /Couldn’t reach/],
  ['the reply is not JSON', () => Promise.resolve(new Response('<html>')), /couldn’t complete/],
])('explains it when %s, and can check again', async (_, failure, title) => {
  fetchMock.mockImplementation(failure)
  const user = await submit()
  await resultHeading(title)
  reply(checkOf({ company: COMPANY }))
  await user.click(screen.getByRole('button', { name: 'Check again' }))
  await resultHeading('TEST FIXTURE PRIVATE LIMITED')
})

it('gives up on a server that never answers', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
  try {
    fetchMock.mockImplementation(
      (_, options) =>
        new Promise((_, reject) => {
          options!.signal!.addEventListener('abort', () => reject(new DOMException('', 'AbortError')))
        }),
    )
    render(<SingleCheck />)
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    await user.type(screen.getByLabelText('CIN'), VALID)
    await user.click(screen.getByRole('button', { name: 'Check CIN' }))
    await vi.advanceTimersByTimeAsync(14_000)
    expect(screen.queryByText(/took too long/)).toBeNull()
    await vi.advanceTimersByTimeAsync(2_000)
    await resultHeading(/took too long/)
  } finally {
    vi.useRealTimers()
  }
})

it('shows the request ID for a server error', async () => {
  fetchMock.mockImplementation(async () =>
    Response.json({ error: {} }, { status: 500, headers: { 'X-Request-ID': 'req-42' } }),
  )
  await submit()
  await waitFor(() => expect(screen.getByText(/req-42/)).toBeTruthy())
})
