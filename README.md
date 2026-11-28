# Google Sheets Lab

Google Sheets Lab v1 — read-only workbook exporter for a VPS-hosted Docker service. It exports Google Sheets structure, values, formulas, validations, formatting metadata and an optional local Apps Script bundle into a ZIP package designed for review in ChatGPT.

> **Current MVP scope:** export and inspect. This version does not write to Google Sheets, execute Apps Script, clone spreadsheets, or deploy code. Production writes are deliberately out of scope until snapshot/diff/approval controls are implemented.

## What it exports

- Spreadsheet metadata: title, locale, time zone, URL, named ranges and developer metadata returned by the Sheets API.
- Sheet metadata and grid data, including entered values, effective values, formatted values, entered/effective formats, notes, hyperlinks, text runs, data validation and pivot/data-source cell structures returned by the API.
- Formula index with A1 cell addresses and calculated/formatted results.
- Separate indexes for data validation and cell formatting.
- Optional Apps Script source bundle from a mounted directory. It excludes credentials, token files, dependency folders and Git internals.
- Manifest with source metadata, export timestamp, sheet counts, formula counts and archive details.

The exporter uses the Sheets API method spreadsheets.get with includeGridData=true. Google documents that grid data is excluded by default and can be requested with includeGridData; field masks and ranges can be used later for more selective exports. See the [Sheets API reference](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets/get).

## Architecture

~~~text
ChatGPT / operator
       |
       | HTTPS or SSH tunnel + Bearer API token
       v
FastAPI service (Docker)
       |
       +-- Google Sheets API (read-only)
       +-- Google Drive API (metadata only)
       |
       +-- /data/exports/*.zip
       +-- optional /data/script-bundle (clasp checkout)
~~~

The service authenticates to Google using a service-account JSON key mounted as a read-only Docker file. Share the target spreadsheet with the service-account email as a Viewer. The key is stored outside the Git repository.

## Quick start on VPS

### 1. Create a Google service account

1. Create or select a Google Cloud project.
2. Enable Google Sheets API and Google Drive API.
3. Create a service account and generate a JSON key.
4. Copy the key to a directory outside the repository. The container runs with UID/GID 10001, so make the key readable by that group only:

~~~bash
sudo install -d -o root -g 10001 -m 750 /etc/google-sheets-lab
sudo install -o root -g 10001 -m 640 /path/to/downloaded-key.json \
  /etc/google-sheets-lab/google-service-account.json
~~~

The host file remains owned by root and is not world-readable. The container's non-root lab user belongs to GID 10001 and can read it through the read-only bind mount.

5. Open the JSON key locally and copy its client_email.
6. Share the spreadsheet with that email as Viewer.

A service account only sees files that have been shared with it or are otherwise accessible to it. This MVP requests read-only Sheets and Drive metadata scopes.

### 2. Configure the service

~~~bash
git clone https://github.com/brusvv/google-sheets-lab.git
cd google-sheets-lab
git checkout feature/workbook-exporter
cp .env.example .env
mkdir -p script-bundle
openssl rand -hex 32
~~~

Copy the generated random value into LAB_API_TOKEN in .env. The service-account path is configured in docker-compose.yml and points to /etc/google-sheets-lab/google-service-account.json. Never commit .env or the key.

Example .env:

~~~dotenv
LAB_API_TOKEN=
GOOGLE_SERVICE_ACCOUNT_FILE=/run/secrets/google-service-account.json
EXPORT_DIR=/data/exports
MAX_EXPORT_BYTES=104857600
EXPORT_RETENTION_DAYS=7
SCRIPT_BUNDLE_DIR=/data/script-bundle
HOST=0.0.0.0
PORT=8000
~~~

### 3. Start

~~~bash
docker compose up -d --build
docker compose logs -f
~~~

The compose file binds the service to 127.0.0.1:8000 by default. For remote use, prefer an SSH tunnel:

~~~bash
ssh -L 8000:127.0.0.1:8000 user@your-vps
~~~

Then access the API locally at http://127.0.0.1:8000. Do not expose the API directly to the public internet without TLS, a firewall and an additional access-control layer.

### 4. Export a workbook

~~~bash
curl -X POST http://127.0.0.1:8000/v1/exports \
  -H "Authorization: Bearer $LAB_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"spreadsheet_id":"YOUR_GOOGLE_SPREADSHEET_ID"}'
~~~

The response contains an export_id and a download_url. Download the ZIP:

~~~bash
curl -L \
  -H "Authorization: Bearer $LAB_API_TOKEN" \
  http://127.0.0.1:8000/v1/exports/EXPORT_ID.zip \
  -o workbook-export.zip
~~~

You can also enable include_script_bundle: true in the request. In that case, files from SCRIPT_BUNDLE_DIR are added under scripts/bundle/. Put a clasp pull checkout in that directory first. The exporter intentionally excludes .clasprc.json, credential/token files, .git, node_modules, virtual environments and caches.

## API

All /v1/* routes require Authorization: Bearer token.

| Method | Path | Purpose |
|---|---|---|
| GET | /healthz | Health check |
| POST | /v1/exports | Create a workbook ZIP export |
| GET | /v1/exports | List recent exports |
| GET | /v1/exports/{export_id} | Read export metadata |
| GET | /v1/exports/{export_id}.zip | Download ZIP |

Interactive API docs are disabled in this initial deployment to reduce the public attack surface.

## ZIP layout

~~~text
workbook-export/
├── manifest.json
├── README.txt
├── spreadsheet.json
├── sheets/
│   ├── Products-123456.json
│   └── Supplies-234567.json
├── formulas/
│   └── all-formulas.json
├── validations.json
├── formatting.json
└── scripts/
    ├── README.md
    └── bundle/                 # optional, from SCRIPT_BUNDLE_DIR
~~~

Each sheet JSON keeps the raw data grids returned by Google, renamed to grid_data, so no cell-level fields are silently flattened away. Formula and validation indexes are convenience views over this raw payload.

## Local development

~~~bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
uvicorn app.api:app --reload
~~~

The unit tests use sample Google API payloads and do not require Google credentials. For a live export, set the environment variables from .env.example and mount a valid service-account key.

## Security notes

- Read-only Google scopes only: spreadsheets.readonly and drive.metadata.readonly.
- The service-account key is mounted from outside the repository and is never baked into the image.
- Export API routes require a separate random bearer token.
- The compose file only publishes to loopback by default.
- ZIP exports are stored in a Docker volume and pruned by retention age.
- Do not include real customer data in test fixtures.
- Anyone who can download an export can read its workbook contents; protect the API and the export volume accordingly.

## Roadmap

1. MVP exporter — current implementation.
2. Snapshot comparison and incremental exports.
3. clasp sync and Apps Script source indexing.
4. Unit and integration test runner against a disposable spreadsheet copy.
5. ChatGPT-facing connector workflow and approved write/deploy operations.

See docs/architecture.md.
