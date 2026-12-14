# Switch an existing Local Files bridge on Windows

Use this one-time migration with a running ConHub 0.7.0 installation. Use
the same Windows account and environment that normally starts ConHub.
Keep the original standalone launcher and Python environment for recovery.
The scripts operate only on the existing `constantine-files.yaml` profile
with one absolute `run_local_files_mcp.cmd` command and a loopback listener.
Review the [access rules and migration notes](../INSPECTION.md#upgrade-and-rollback)
before switching.

1. Open `Activate-LocalFiles.cmd` from this checkout. Leave Local Files running
   during setup. The script locates the active Hub, prepares the bundled
   Python environment and runs the same 32-tool disposable test as
   `setup.ps1 -PrepareOnly`. Use Python 3.10+ x64 and a network connection
   for pip. To choose another Python interpreter on first install, run
   `python.exe -I -B prepare_local_files.py` with that interpreter.
2. At **READY**, stop only Local Files in ConHub. If already stopped,
   switching proceeds immediately. The script waits up to five minutes.
3. At **Bundled Local Files selected**, start Local Files in ConHub. Run
   Doctor, refresh the connected client's tools and verify 0.2.0 with
   32 tools, the original roots and permissions. Test writes only on
   disposable files. Setup alone cannot establish client acceptance.

The command is replaced in place, preserving other profile bytes. The
previous command scalar and selected target are saved next to the profile
in `constantine-files.previous-command.json`. Keep this file private.
The script leaves the access configuration and original launcher alone.
It never starts or stops a tunnel. If preparation fails, keep the old bridge.

For rollback while the bundled Python environment is available, run
`Rollback-LocalFiles.cmd`, stop only Local Files at **READY**, then start
it when prompted. If the bundled environment was removed, stop Local Files
and restore the original command from the saved scalar using a trusted
local editor. Restart and confirm the original inventory.
