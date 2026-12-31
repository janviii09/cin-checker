import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { CinCheck } from './api'
import { App } from './App'
import { bulkOf, checkFor, NO_DETAILS } from './testData'

const FOUND = 'U72200DL2019PTC123456' // made up
const STRUCK_OFF = 'L72200MH1995PLC123456'
const MISSING = 'U72200ZZ2019PTC999999'
const FAILED = 'U72200KA2020PTC777777'

const FRESHNESS = { snapshot_date: '2026-10-13', fetched_at: '2026-12-31T12:00:00Z', stale: false }
const RESULTS: CinCheck[] = [
  checkFor(FOUND, {
    verdict: 'FOUND',
    company: { ...NO_DETAILS, name: 'ALPHA LTD', status: 'Active' },
    source_freshness: FRESHNESS,
  }),
  checkFor(STRUCK_OFF, {
    verdict: 'FOUND',
    company: { ...NO_DETAILS, name: 'BETA LTD', status: 'Strike Off' },
    source_freshness: { ...FRESHNESS, stale: true },
  }),
  checkFor(MISSING, { warnings: ['State code is unknown.'], source_freshness: FRESHNESS }),
  checkFor('BAD', {
    verdict: 'INVALID_FORMAT',
    input_error: { code: 'WRONG_LENGTH', message: 'Too short.' },
  }),
  checkFor(FAILED, { verdict: 'LOOKUP_UNAVAILABLE' }),
]
const CSV = ['CIN', FOUND, STRUCK_OFF, MISSING, 'bad', FAILED].join('\n')

const fetchMock = vi.fn<typeof fetch>()

beforeEach(() => vi.stubGlobal('fetch', fetchMock))

afterEach(() => {
  cleanup()
  fetchMock.mockReset()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const fileInput = () => screen.getByLabelText<HTMLInputElement>(/CSV file|\.csv/)

async function open() {
  const user = userEvent.setup()
  render(<App />)
  await user.click(screen.getByRole('button', { name: 'CSV file' }))
  return user
}

async function checkFile(text = CSV) {
  const user = await open()
  await user.upload(fileInput(), new File([text], 'vendors.csv'))
  await user.click(await screen.findByRole('button', { name: /^Check \d+ CIN/ }))
  return user
}

it('says up front, in both modes, that LLPs cannot be checked', async () => {
  const user = userEvent.setup()
  render(<App />)
  expect(screen.getByText(/LLPs\) have an LLPIN instead of a CIN/)).toBeTruthy()
  await user.click(screen.getByRole('button', { name: 'CSV file' }))
  expect(screen.getByText(/LLPs\) have an LLPIN instead of a CIN/)).toBeTruthy()
})

it('checks a file and shows the counts and a row for each CIN', async () => {
  fetchMock.mockImplementation(async () => Response.json(bulkOf(RESULTS)))
  await checkFile()
  const section = await screen.findByRole('region', { name: 'Checked 5 CINs' })

  const [url, options] = fetchMock.mock.calls[0]!
  expect(url).toBe('http://127.0.0.1:8000/cin/bulk')
  expect(JSON.parse(String(options!.body))).toEqual({
    cins: [FOUND, STRUCK_OFF, MISSING, 'bad', FAILED],
  })

  const counts = [...section.querySelectorAll('dl > div')].map((div) => div.textContent)
  expect(counts).toEqual(['Found2', 'Not found1', 'Invalid format1', 'Lookup unavailable1'])

  const row = (name: RegExp) => within(section).getByRole('row', { name })
  expect(row(/^2 U72200DL2019PTC123456 ?ALPHA LTD Found$/)).toBeTruthy()
  expect(row(/^3 .*BETA LTD ?\(Strike Off\).*Older saved copy.* Found$/)).toBeTruthy()
  expect(row(/^4 .*State code is unknown\. Not found$/)).toBeTruthy()
  expect(row(/^5 bad ?Too short\. Invalid format$/)).toBeTruthy()
  expect(row(/^6 .* Lookup unavailable$/)).toBeTruthy()
  expect(within(section).getByRole('note').textContent).toBe('Caveat from the server.')
})

it('offers to check again only when some lookups were unavailable', async () => {
  fetchMock.mockImplementation(async () => Response.json(bulkOf(RESULTS)))
  const user = await checkFile()
  await screen.findByText(/didn’t answer for 1 CIN\./)
  const found = RESULTS.map((r) => ({ ...r, verdict: 'NOT_FOUND' as const }))
  fetchMock.mockImplementation(async () => Response.json(bulkOf(found)))
  await user.click(screen.getByRole('button', { name: 'Check again' }))
  await vi.waitFor(() => expect(screen.queryByRole('button', { name: 'Check again' })).toBeNull())
  expect(screen.getByRole('button', { name: 'Download report' })).toBeTruthy()
})

it('explains a bad file without a request, and accepts a corrected one', async () => {
  const user = await open()
  await user.upload(fileInput(), new File(['Name\nX,Y'], 'vendors.csv'))
  expect((await screen.findByRole('alert')).textContent).toMatch(/No CIN column/)
  expect(fetchMock).not.toHaveBeenCalled()
  await user.upload(fileInput(), new File([CSV], 'vendors.csv'))
  expect(await screen.findByRole('button', { name: 'Check 5 CINs' })).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
})

it('drops a late answer about a file that was replaced', async () => {
  let answer!: (response: Response) => void
  fetchMock.mockImplementation(() => new Promise((resolve) => (answer = resolve)))
  const user = await checkFile()
  expect(screen.getByText(/up to 30\s+seconds/)).toBeTruthy()
  await user.upload(fileInput(), new File([`CIN\n${FOUND}`], 'other.csv'))
  await screen.findByRole('button', { name: 'Check 1 CIN' })
  answer(Response.json(bulkOf(RESULTS)))
  await new Promise((resolve) => setTimeout(resolve, 20))
  expect(screen.queryByText('ALPHA LTD')).toBeNull()
})

it('explains a failed request and can check again', async () => {
  fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))
  const user = await checkFile()
  await screen.findByRole('heading', { name: /Couldn’t reach/ })
  fetchMock.mockImplementation(async () => Response.json(bulkOf(RESULTS)))
  await user.click(screen.getByRole('button', { name: 'Check again' }))
  await screen.findByRole('heading', { name: 'Checked 5 CINs' })
})

it('keeps the file result while the other mode is used', async () => {
  fetchMock.mockImplementation(async () => Response.json(bulkOf(RESULTS)))
  const user = await checkFile()
  await screen.findByRole('heading', { name: 'Checked 5 CINs' })
  await user.click(screen.getByRole('button', { name: 'One CIN' }))
  expect(screen.queryByRole('heading', { name: 'Checked 5 CINs' })).toBeNull()
  await user.click(screen.getByRole('button', { name: 'CSV file' }))
  expect(screen.getByRole('heading', { name: 'Checked 5 CINs' })).toBeTruthy()
})
