# Changelog

## 0.8.3 - 2026-12-20 - Tunnel health port conflicts

- Godot and Blender now share the Local Files fallback for verified Codex or in-process listener conflicts. Godot restart, recovery and project switching check the active endpoint. External tunnels retain their ownership.
- Godot allows two seconds for editor status after connecting and avoids launching another editor when an existing listener fails to identify the project.
- Windows release checks exercise all three adapters together with occupied health ports and run the Local Files server suite alongside Godot, Claudius and Helper checks.

## 0.8.2 - 2026-12-18 - Local Files and dashboard

- Local Files detects a Codex or Hub conflict on the health port and lets Windows assign a free loopback port. Status checks verify the tunnel process, address, ID, command and MCP readiness. The next launch uses the configured port again when available.
- Removed the NVIDIA App MCP adapter, controls, status checks, startup hooks and animation from ConHub. The updater backs up and retires matching bundled artwork. External software, user-modified images and tunnel profiles are preserved.
- Added occupied-port lifecycle and endpoint substitution tests. Isolated the UI smoke test's Blender settings.

## 0.8.1 — 2026-12-15 — Blender MCP recovery

- ConHub replaces its own Blender tunnel after the current process reports a terminal stdio MCP exit, even if the wrapper still responds to health checks. Recovery skips application startup and never replays a tool call.
- Automatic retries are at least 15 seconds apart, with up to three attempts in a rolling five-minute window. Manual controls remain available. External tunnels and ordinary tool errors do not trigger recovery.
- Pair with the Tools_C 4.5.2 Blender adapter patch to bound oversized tool responses before transport.

## 0.8.0 — 2026-12-15 — Godot MCP for Tools_C 4.5.0 "Godot Fix"

### Fixed

- Godot MCP lists every `godot-*` owner plus `verification` from the Tools_C manifest again. The 0.7.1 release had restored the fixed three-skill adapter, so `godot-gameplay-implementation` and `godot-runtime-evidence` were unreadable while `verified` stayed true.
- A headless Godot import or automation run beside an open editor or game no longer logs "failed to listen" errors. The project addon (0.2.0) opens 6262 only in an interactive editor and 6263 only in windowed runs, never registers its autoload during imports, and reports a busy port as a warning. ConHub reports older project addons as outdated so the update replaces them.

### Changed

- Skill context comes from Tools_C `mcp_runtime.context()`: same documents, receipts and continuation as the Blender bridge. No route keeps `ok: false`; owners outside Godot are listed as handoff.

### Added

- `verify_install.py` checks the delivered adapter copy and the configured Tools_C catalog. The updater runs it after applying an update and rolls back a stale adapter. Its output is UTF-8 on any console code page, and an internal failure of the check returns exit code 5 and never triggers a rollback. CI verifies the published package, a real v0.7.1 upgrade and the 0.7.1 downgrade replay, with mandatory Godot 4.8 engine and Tools_C integration tests against Tools_C 4.5.0 and 4.4.5.

## 0.7.1 — 2026-12-14

- Report Local Files MCP 0.2.0 during initialization and verify agreement with the information tool during setup.
- Ship the optional Windows activation and rollback scripts under `adapters/local-files-inspection/migration`. Existing profiles retain their commands and access rules.
- Check all five migration files during upgrade and recovery tests.

## 0.7.0 — 2026-12-14

### Added

- Bundle Local Files MCP 0.2.0 with 17 inspection tools for files, archives, structured data and SQLite. The tool inventory now includes 24 read operations and eight writes.
- Add a setup check that exercises all 32 tools through the Windows launcher on a disposable root.
- Guard extraction publication, retries and receipt capacity. Reject active SQLite sidecars and release database handles on cancellation, timeout or worker exit.

### Upgrade

- Existing standalone servers keep their launchers and access rules. Follow the [migration and rollback guide](adapters/local-files-mcp/INSPECTION.md) to opt into the packaged adapter.
- Built-in deny rules apply to both old and new operations. New example configurations grant read access to one placeholder folder. Hub-owned Local Files tunnels retain the 0.6.2 concurrency limit.

## 0.6.2 — 2026-12-13

### Fixed
- Apply the existing shared-stdio transport workaround to Hub-owned Local Files MCP tunnels: every Start, Restart and recovery launch uses `--mcp.max-concurrent-requests 1`. Concurrent tunnel workers could misroute responses and close the shared pipe, terminating the file server while the tunnel stayed alive and reported a missing/exited command PID.
- Deliver the fix in ConHub's tunnel launcher, so existing Local Files profiles and separately installed Python servers benefit from the normal Hub update.

### Validation
- Add a real-process Local Files launch regression covering Start, Restart and recovery after a dead MCP child. Existing stale-health detection and external-process ownership checks remain in place.

### Notes
- Local Files requests now run sequentially within a Hub-owned tunnel; a slow file operation delays queued requests. External launchers need to supply the same concurrency option themselves.
- Keep the stable update ZIP/checksum names and existing configuration compatible with 0.6.1.

## 0.6.1 — 2026-11-19

### Added
- **Restart Server** on the Claudius MCP card: replaces the `blender_mcp_server.py` process behind Claude's gateway so server changes (`deployment_info.restart_required`) load without restarting Claude Desktop. ConHub raises `restart_generation` in `claudius.json`; the gateway that owns the process applies it only while no request is in flight, replays the client's MCP `initialize`/`initialized` to the new server, then stops the old one. A failed handshake keeps the old server and records `restart_error`.
- Gateway state reports `child_started_utc`, `restarts`, `restart_generation_applied` and `restart_error`; Doctor shows them.

### Notes
- The existing Blender MCP **Restart** restarts the Jarvis tunnel profile only; Claude's server process is owned by the Claudius gateway. Gateways started before 0.6.1 need one Claude Desktop restart to load the new gateway.

## 0.6.0 — 2026-11-18

### Added
- **Claudius MCP**: Claude Desktop's own channel to Blender MCP_Con, first on the dashboard above Local Files and first in Active MCP Bridges, with its own icon on the card, the bridge row and the Doctor window.
- Stdio gateway `adapters/claudius-channel` (standard library only). ConHub's switch is re-read before every `tools/call`; a closed channel answers `CLAUDIUS_CHANNEL_CLOSED` locally and forwards nothing. Discovery keeps working, so reopening needs no Claude restart. Missing or unreadable switch fails closed.
- One-entry Claude Desktop registration (`mcpServers.blender-mcp-con`) with a timestamped backup; all other settings are preserved and repeated registration is a no-op.
- Gateway heartbeat with forwarded/refused call counters, client identity and live-process check shown on the card and in Doctor.

### Changed
- Claudius is independent of Jarvis tunnels: Start All, Stop Managed and external-tunnel protection never change it.
- The Blender server command is taken from the Blender MCP tunnel profile, so both channels run the same server code.

### Validation
- Gateway regressions: closed-channel refusal without forwarding, live switch toggling, fail-closed unreadable config, missing server.
- UI smoke: card order and icon, bridge row, four adapter Start actions, Claudius controls staying enabled while Jarvis tunnels are external, hermetic registration/backup/idempotency.

## 0.5.6 — 2026-11-05

### Fixed
- Keep confirmed stdio command exits degraded even if the current tunnel still advertises a live wrapper PID and cached green health. A fresh owned process resets the failure; late output from an old process cannot affect its replacement.
- Retain process ownership and abort replacement when Stop fails or exit is not confirmed. Application cleanup still attempts the remaining adapters.
- Honor cancellation before process creation and after connection probes, preventing a canceled recovery Start from spawning a late tunnel.
- Limit active Godot tunnel MCP workers to one to prevent confirmed shared-stdio response misrouting and upstream pipe closure. Other adapter launch settings remain unchanged.
- Preserve editor/runtime bridge failure reasons in diagnostics; report connection/status timeouts instead of treating every missing runtime response as idle.
- Describe the actual tunnel/editor recovery checks and runtime availability separately, without claiming an MCP roundtrip.

### Validation
- Controlled process-stop failures, stale-health/terminal-exit fixtures, late process output, ReConnect confirmation/exhaustion/cancellation, bridge timeout diagnostics, concurrent stdio requests and existing application regressions.
- Reproduced the shared-stdio response routing failure against the installed tunnel client; one active Godot MCP worker delivered all responses correctly. Full live Godot endurance remains separate acceptance work.

## 0.5.5 — 2026-11-03

### Added
- Layered, double-buffered Jensen animation in the existing NVIDIA Utility card, driven by the adapter's local MCP and tunnel states.
- Fixed normalized eye anchors: left dollar rotates counterclockwise, right dollar clockwise; independent rotating/pulsing rays, connection bursts and sparkles.
- Smooth connection/loss transitions without restarting unchanged states; suspend frame rendering while hidden, minimized or stably disconnected.
- Build and release verification of all six supplied transparent PNGs, plus a checksum-pinned v0.5.4 upgrade/rollback fixture.

### Changed
- Replace the static legacy Jensen artwork with the six JensenAnimation assets; no legacy or installed-dist resource fallback.
- Keep release asset names and the existing auto-update protocol compatible with v0.5.4.

## 0.5.4 — 2026-11-03

### Added
- NVIDIA App MCP in Utility, with local protocol discovery, diagnostics and ownership-safe tunnel controls.
- Opt-in ReConnect fallback: three cycles of Restart, Restart, Stop/Doctor/Start; cancel, early success and manual rearm after nine failures.
- Stable Windows tray GUID/AppUserModelID and guarded legacy-history preview with explicit exact-entry cleanup.

### Changed
- Product display name is ConHub.; larger logo, two-color title, Home and project chooser in the top bar.
- Keep legacy executable, archive, configuration and profile identifiers for update compatibility.
- Stable releases require an approved manual workflow; upgrade fixtures use the real checksum-pinned v0.3.1 archive.

### Fixed
- Bound Godot traversal/encoding and MCP responses; cancel socket work and reject malformed, oversized or mismatched responses.
- Serialize Godot lifecycle operations and terminate owned Doctor/setup children on cancellation.


## 0.4.4 — 2026-10-31

### Fixed
- Detect an exited MCP stdio child even when tunnel-client keeps `/readyz` and its cached channel probe green.
- Show the unavailable MCP server as degraded and let Start recover its Hub-owned tunnel instead of reporting that it is already ready.
- Preserve external tunnel ownership during recovery and project switching; Doctor uses a separate health port for degraded tunnels too.

## 0.4.3 — 2026-10-30

### Fixed
- Correct log trimming: deleting a protected RichEdit selection was rejected, so the native log kept growing and the failed edit was retried on every new line.
- Render bounded plain-text log snapshots in batches instead of updating and scrolling for every incoming line.
- Keep collecting recent diagnostics in memory while Hub is in the tray or the log panel is collapsed; refresh the view when shown again.
- Disable automatic URL formatting in diagnostic output and apply the same display bound when toggling verbose mode.

## 0.4.2 — 2026-10-29

### Fixed
- Notify when Allowlist folders become unavailable, with actions to remove their entries, open settings, or defer the notification.
- Keep unavailable folders editable; select a new location without changing their read/write/delete permissions.
- Allow removal of every unavailable entry without granting implicit access. Local Files remains stopped until an accessible folder is allowed.
- Recheck folder availability before cleanup, preserve other configuration fields, and keep one previous-config backup.

## 0.4.1 — 2026-10-29

### Fixed
- Hub opens when the selected Godot project has moved, is unavailable, or has not been selected yet. Add or switch projects from the sidebar.
- Check the project before starting Godot MCP or installing its addon, without recreating missing project folders or silently selecting another project.
- An unavailable Local Files folder no longer makes a successful Godot project switch appear to fail; its access issue is logged separately.

## 0.4.0 — 2026-10-28

### Added
- Register and switch Godot project folders from the right sidebar; previous projects remain available.
- Show each MCP service and its bridge state with an independent Stop button.
- Drag-and-drop file inbox at `F:\ChatGPT\Constantine Hub Files`, with non-overwriting copies and agent access through Local Files MCP.
- Copy an asset-installation request with the selected file and active project.

### Changed
- Use the supplied CH_Ico artwork for the executable, window, tray and navigation icon.
- Close the window to the tray; Minimize uses the ordinary taskbar.
- Reopening Hub restores its existing instance. Tests do not register tray icons.

### Fixed
- MCP Helper 0.1.2 uses authenticated idle health checks instead of repeated MCP initialization, and avoids routine HTTP log flooding.
- Bound Hub log retention and reduce background polling while hidden.
- Reject Godot bridge commands when the editor belongs to another project.
- Retire obsolete Helper runtime files during updates, with backups for rollback.
