# Advanced File Inspection Pack

The Windows adapter exposes 32 tools over MCP stdio. The existing 15 file
operations keep their argument schemas. Read-only and destructive hints now
describe the maximum effect of each operation. Access checks still run for
every call.

## Tool matrix

| Family | Read-only tools (24) | Write tools (8) |
| --- | --- | --- |
| Files | `files_server_info`, `files_roots`, `files_exists`, `files_stat`, `files_list`, `files_read_text`, `files_search_names`, `files_search_text` | `files_create_directory`, `files_write_text`, `files_edit_text`, `files_append_text`, `files_copy`, `files_move`, `files_delete` |
| Binary and text | `file_inspect`, `file_read`, `file_hash`, `file_compare` | — |
| Archives | `archive_inspect`, `archive_read_text`, `archive_search`, `archive_test` | `archive_extract` |
| Structured data | `data_inspect`, `data_read`, `data_search` | — |
| SQLite | `sqlite_inspect`, `sqlite_read_rows`, `sqlite_query`, `sqlite_search_text`, `sqlite_integrity_check` | — |

Copy, move, write, edit and delete carry the destructive hint because they
can replace or remove data. Append, directory creation and extraction are
additive writes. Check the current `tools/list` response for parameter schemas.

## Formats and limits

- Use `file_read` for bounded text, hexadecimal or Base64 slices up to 16,384
  bytes. Follow cursors for hashing and comparison until the final result.
- Structured readers support JSONL, NDJSON, JSONL.ZST, JSON, YAML, TOML, XML,
  CSV, TSV and INI. Use JSON Pointer syntax for field selection. Search a
  specific field and project only the fields you need.
- ZIP, TAR, gzip, bzip2, xz and Zstandard use bounded readers. Reading 7Z
  and RAR requires the system-provided Windows `archiveint.dll` with
  libarchive 3.8.8 or later and the required exports. Unsupported variants
  can return `unsupported_codec`. Solid RAR4 support is incomplete.
  Encrypted archives and multi-volume sets are outside the supported scope.
- SQLite reads require a standalone database. If a WAL, SHM or journal is
  present, obtain a consistent standalone snapshot through the database
  owner. Never remove sidecars to make a live database appear standalone.
  A live SQLite cursor holds a read handle that can block writes. Cancel
  unused cursors promptly. Default idle expiry is five seconds for SQLite
  and 300 seconds for other inspectors.

Example arguments for `data_search` on a synthetic fixture in a readable root

```json
{
  "path": "C:\\Fixtures\\messages.jsonl.zst",
  "fields": ["/payload/content/0/text"],
  "query": "marker",
  "return_fields": ["/id"],
  "limit": 10,
  "request_id": "sample-search-1"
}
```

Continue with the same arguments and `cursor` set to the last
`next_cursor`. An empty page with a cursor can still have more data. Retry
only the most recent request with the same arguments. To stop early, pass
the current cursor and `cancel: true`. On expiry, restart with a fresh
request ID and recheck `source_revision`. Inspect warnings on every page.
A `partial` page can mean that oversized or invalid records were skipped.
The default record limit is 2,000,000 bytes. Output also has a serialized
page budget of 65,536 bytes including overhead.

## Configuration and recovery

Review the policy before enabling an existing profile. Built-in name
restrictions apply even if the old configuration has no deny entries.
Optional `deny_paths` and `deny_components` extend the restrictions. A more
specific allowed root does not override them. `DENY-PROPOSAL.json` contains
synthetic policy examples and is rejected as a server configuration.
Listings and searches report only authorized, visible entries. Name
filtering cannot detect arbitrary secrets in otherwise readable content.

For extraction, inspect the archive first. Supply the returned
`source_revision`, a new destination directory under a writable parent,
a unique `request_id` and either selected member IDs or `all: true`.
Retry identical arguments with the original ID after a lost response.
The receipt confirms publication. The contents can change afterwards.

Keep the audit directory private to the service. All instances sharing
a receipt directory must use the same locking protocol. The persistent
`.capacity.lock` file is outside the 4,096-receipt quota. Leave it in place.
Retry `busy` with the same request. For `receipt_capacity`, reconcile
completed operations and archive only receipts past the agreed retry
window. Removing a receipt removes the associated replay protection.
For `recovery_required`, stop writes to that destination. Preserve the
audit trail, receipt, staging tree and destination for manual reconciliation.
Do not automatically delete, overwrite or republish ambiguous results.

## Upgrade and rollback

ConHub 0.7.0 includes this package under `adapters/local-files-inspection`.
A separately installed server continues to use its original files. The
updater does not redirect an existing tunnel, copy a virtual environment,
or grant any new filesystem rights.

1. Record the current launcher path and keep the previous installation and
   profile available for rollback. Use a protected location for backups.
2. Open PowerShell in the bundled directory and run
   `./setup.ps1 -PrepareOnly`. This installs the dependencies in the local
   `.venv` and exercises all 32 tools through the actual launcher in a
   disposable directory. The test passes a temporary configuration to the
   child process. It leaves the real profile and configuration untouched.
   Use `-PythonExe` to choose a specific x64 interpreter. To repeat only the
   check, run `.\.venv\Scripts\python.exe -B -I verify_install.py`.
3. Review the deny rules. Use the existing configuration and keep the same
   tunnel ID, app ID, profile name and listener. With Local Files stopped,
   select the absolute path to the bundled `run_local_files_mcp.cmd` as the
   existing profile's MCP command. Keep the concurrency limit at one. Start
   Local Files and refresh tool discovery in the connected client.
4. Check `files_server_info` for 0.2.0, confirm 32 tools, then run the
   synthetic checks through the live connection. Verify paging, retry,
   cancellation, input hashes, denied access, audited writes and cleanup.
   Use only a disposable authorized root. Avoid copying real user data.
5. On failure, stop Local Files and restore the former launcher path.
   Restart and verify the previous tool inventory and roots. Preserve
   extraction receipts and audit logs. The Hub updater's own file rollback
   does not reverse a manual profile change.

Subsequent updates in the same Hub directory deliver the bundled source.
Repeat setup if dependency requirements change. The installed Python
runtime must be available on the target machine.

## Reproducing PASS 3

Use an isolated Windows checkout with a current system archive library.
From this directory run

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[inspection,test]"
.\.venv\Scripts\python.exe -B -I -m pytest -q -ra -p no:cacheprovider
.\.venv\Scripts\python.exe -B -u tests\measure_security.py
```

The pre-publication Windows run used Python 3.14.2, MCP SDK 2.2.0 and
pytest 8.4.2. All 168 tests passed in 60.87 seconds. The 12 stress waves
started 48 workers. After every wave the parent had 167 handles and no
remaining children. Peak job memory was 64,307,200 bytes. Source hashes
and modification times were unchanged. The run used synthetic fixtures
and a temporary CMD launcher. The public checkout uses a relative venv
path and synthetic profile names. Live tunnel acceptance remains separate.

Linux checks cover portable paths only. Windows Job Objects, NTFS handle
semantics, database locks and native archive codecs require Windows tests.
