@tool
extends RefCounted
## Decides whether the ConHub bridges may open their TCP ports in this process.
## Headless imports, parse gates and scripted scenarios run beside a user's open
## editor or game, so they must not compete for 6262/6263 or log port errors.

const RUNTIME_HEADLESS_ENV := "CONSTANTINE_MCP_RUNTIME_HEADLESS"


static func is_headless() -> bool:
	return DisplayServer.get_name() == "headless"


static func is_import_run() -> bool:
	return OS.get_cmdline_args().has("--import")


## The editor bridge serves an interactive editor only.
static func editor_bridge_allowed() -> bool:
	return not (is_headless() or is_import_run())


## ConHub launches managed game runs with a window. A headless runtime opts in explicitly.
static func runtime_bridge_allowed() -> bool:
	return not is_headless() or OS.get_environment(RUNTIME_HEADLESS_ENV) == "1"


## Port busy or unavailable: a warning, never an error line, and the bridge stays inactive.
static func warn_unavailable(label: String, host: String, port: int, err: int) -> void:
	push_warning("Constantine MCP %s bridge is inactive: %s:%d is unavailable (error %d). Another editor or game probably owns the port; close it or select that instance in ConHub." % [label, host, port, err])
