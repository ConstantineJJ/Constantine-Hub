# Constantine Hub — Project Pulse

## 2026-12-20 · v0.8.3 integration notes

Godot, Blender and Local Files share health endpoint selection in TunnelProfileAdapterBase. For new UI work, use adapter status and its Health detail. A profile port can belong to another service while the owned tunnel is healthy on a temporary loopback port. Keep editor identity and runtime availability separate. Preserve the release checks for all five bridges when integrating the cabinet.

## 2026-12-18 · Stable v0.8.2

[Release](https://github.com/ConstantineJJ/Constantine-Hub/releases/tag/v0.8.2) · [PR #30](https://github.com/ConstantineJJ/Constantine-Hub/pull/30) · [7a80bff7af1fb828795f21ae417be3fb86e4cd33](https://github.com/ConstantineJJ/Constantine-Hub/commit/7a80bff7af1fb828795f21ae417be3fb86e4cd33)

Use this revision as the integration baseline for changes built on 0.8.1. Preserve any local work before moving to the new base.

### Local Files MCP

A Codex proxy held the default health port `127.0.0.1:8081`. Profile and launcher checks passed, but the tunnel could not bind its listener. Reinstalling the ChatGPT plugin does not release a local port.

- [HealthListener.cs](apps/ConstantineHub/Adapters/LocalFiles/HealthListener.cs) checks the Windows listener PID. For a confirmed Codex or Hub conflict, [LocalFilesAdapter.cs](apps/ConstantineHub/Adapters/LocalFiles/LocalFilesAdapter.cs) asks tunnel-client to bind `127.0.0.1:0`. It verifies the assigned address and PID before the normal tunnel identity and readiness checks. Unknown listeners and external tunnels remain protected.
- Read the active address from Hub diagnostics. It can change on restart. The next launch uses the configured port when available. Keep the existing tunnel ID, YAML, allowlist and single-worker stdio policy.
- Confirmed after the Windows update with the original port still busy. The temporary listener returned HTTP 200 on `/readyz`, the main channel reported `ok`, and ChatGPT successfully called `files_server_info`, `files_roots` and `files_stat`. All 32 Local Files 0.2.0 tools passed separately over stdio on a disposable root.

### Dashboard and upgrade

The NVIDIA App MCP adapter, controls, probes, lifecycle hooks and animation were removed in [8a719dc](https://github.com/ConstantineJJ/Constantine-Hub/commit/8a719dcebb5a8e4ba9423a15c6c25c9b09f3a10a). The shared Home button, Godot selector and brand now live in [WorkspaceHeader.cs](apps/ConstantineHub/WorkspaceHeader.cs). Preserve the five remaining services — Claudius, Local Files, Blender, Godot and MCP Helper. Claudius remains independent of global start and stop.

The updater retires known artwork only on an exact hash match and journals the backups. Keep the rollback entries in [PackageRetirement.cs](apps/ConstantineHub.Updater/PackageRetirement.cs). External software, profiles and customized files stay in place.

### Verification

- 425 local smoke assertions passed. The isolated file upgrade and rollback check retired nine original images and restored all eleven fixture files byte for byte.
- [Windows release build](https://github.com/ConstantineJJ/Constantine-Hub/actions/runs/50292900443) and [Local Files tests](https://github.com/ConstantineJJ/Constantine-Hub/actions/runs/50292900725) passed on the release commit.
