# CIN checker

Checks an Indian company's Corporate Identification Number (CIN): whether it is
written correctly, what each part means, and whether the company register has it.
Check one CIN, or up to 100 from a CSV file.

![One CIN checked, with demo data](docs/screenshot.png)

## How it works

```
React page ──> FastAPI ──> validator (offline) ──> cache (SQLite) ──> data.gov.in
                               │
                               └─ badly written? answered here, no lookup
```

Every check ends in one verdict:

| Verdict | Meaning |
|---|---|
| `INVALID_FORMAT` | Badly written. The answer says which part is wrong. |
| `FOUND` | The register has a record. |
| `NOT_FOUND` | Well formed, but not in the data snapshot. |
| `LOOKUP_UNAVAILABLE` | The register did not answer. The decoded parts are still shown. |

A correct format does not prove that a company is genuine, and `NOT_FOUND` does not
mean that it does not exist: the source is a periodic snapshot.

Design choices:

- **Validation never does I/O**, so it works even when the source is down.
- **`NOT_FOUND` is strict.** Any unclear answer from the source becomes
  `LOOKUP_UNAVAILABLE`, so an outage never looks like a missing company.
- **Old answers beat no answer.** If the source fails, an expired cache entry is
  returned and marked `stale`.
- **A slow lookup cannot hold up a file.** Lookups in a batch run five at a time, with
  a time limit for each and for the whole batch.
- **The report is safe to open in Excel.** Cells that could run as formulas are
  neutralized.

## Run it locally

You need Python 3.13, Node 22, and a free API key from data.gov.in (My Account >
Generate API key). Copy `.env.example` to `.env` and add the key.

```
pip install -r backend/requirements-dev.txt
uvicorn backend.main:app --reload --env-file .env
```

In a second terminal:

```
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The API documentation is at http://127.0.0.1:8000/docs.

## Tests

```
python -m pytest
cd frontend && npm test
```

The tests use mocked responses, so they need no key.

## Deploy

The `Dockerfile` builds one service that serves both the page and the API. On Render,
create a Blueprint from this repository: `render.yaml` has the settings, and Render
asks for `DATAGOV_API_KEY`.

| Variable | Purpose | Default |
|---|---|---|
| `DATAGOV_API_KEY` | Your data.gov.in key. Keep it secret. | none |
| `DATAGOV_RESOURCE_ID` | The company master data set | none |
| `CACHE_TTL_HOURS` | How long an answer counts as fresh | `24` |
| `CACHE_DB_PATH` | Where the cache file is | `cin_cache.db` |
| `CORS_ORIGINS` | Other sites that may call the API, separated by commas | local dev servers |

Without a key the app still runs, but every lookup is `LOOKUP_UNAVAILABLE`. On a free
host, the cache is lost whenever the service restarts.

## Limits

- 100 rows and 256 KB per CSV file, and 512 KB per request.
- 120 calls to data.gov.in per minute, for all visitors together.
- Companies only. LLPs have an LLPIN instead of a CIN.
- The state and company-class codes come from a secondary source. Unknown codes give a
  warning, not an error.

## Data

Company data: Ministry of Corporate Affairs, through
[data.gov.in](https://www.data.gov.in/resource/registrars-companies-roc-wise-company-master-data),
under the Government Open Data License - India.
