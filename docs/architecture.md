# Architecture and MVP boundaries

## MVP data flow

1. The operator sends a spreadsheet ID to the authenticated export endpoint.
2. The backend uses a Google service account with read-only scopes.
3. Drive API verifies the file type and reads basic file metadata.
4. Sheets API reads spreadsheet metadata and grid data.
5. The exporter preserves raw per-sheet grid payloads and creates convenience indexes for formulas, validations and cell formats.
6. A ZIP archive and metadata record are saved to the persistent export volume.
7. The operator downloads the ZIP and attaches it to ChatGPT, or stores it in GitHub as a project artifact after reviewing data sensitivity.

## Why service-account access first

For a VPS service this avoids storing an interactive Google user's OAuth refresh token in the first iteration. The owner must explicitly share each spreadsheet with the service-account email. The service account gets no broad Drive write permissions.

Scopes:
- https://www.googleapis.com/auth/spreadsheets.readonly
- https://www.googleapis.com/auth/drive.metadata.readonly

The Drive files.get call requests supportsAllDrives=true so metadata reads can work for shared-drive files where the service account has access.

## Export fidelity

The exporter stores the Sheets API raw grid data for each sheet. It does not try to reproduce Google Sheets formula evaluation locally. userEnteredValue, effectiveValue and formattedValue remain distinct in the raw cell records. The first is the entered formula/value, the second is the calculated value, and the third is the display string.

The convenience formula index resolves A1 addresses using each GridData block's startRow and startColumn, both of which are zero-based in the API response.

## Apps Script source

The Sheets API does not return Apps Script source. Source is kept separately under Git version control and can be exported from a local clasp pull checkout. The optional SCRIPT_BUNDLE_DIR is mounted read-only into the container. Sensitive auth files are excluded from ZIP output.

This MVP does not attempt to run clasp inside the production container and does not store the user's clasp token there.

## Security boundaries

- Read-only Google scopes.
- Service-account JSON is a read-only bind mount.
- Export API requires a separate bearer token.
- The container runs as a non-root user, drops Linux capabilities and uses a read-only root filesystem.
- Host port binds to loopback by default.
- Export volume may contain sensitive workbook data and must be protected and backed up like the source workbook.
- No write endpoints exist in MVP.

## Planned next increments

### v0.2 — Snapshot and diff
- Content hashes for individual sheets and ranges.
- Compare two exports and show changed formulas, values, validation rules, formatting and sheet metadata.
- Delta summary suitable for ChatGPT context.

### v0.3 — Apps Script indexing
- Pull or receive a clasp project checkout.
- Parse .gs files, function declarations, trigger declarations and manifest scopes.
- Link script operations to sheet names and ranges where statically detectable.

### v0.4 — Test sandbox
- User-authorized Drive OAuth for creating temporary copies.
- Copy spreadsheet to a dedicated test folder.
- Seed test fixtures and run controlled scenarios.
- Cleanup only lab-owned temporary copies.

### v0.5 — Runtime integration
- Add Apps Script API execution only after a dedicated test project is configured as an API executable.
- Keep unit tests and Apps Script runtime tests distinct.
- Validate trigger and permission behavior in the real Apps Script environment.

### v1.0 — Controlled deployment
- Snapshot, diff, explicit approval and audit log before any production write.
- No arbitrary batchUpdate tool exposed to a model without a validated change plan.
