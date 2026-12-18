# Reaper MCP 0.1.0 · C0

The diagnostic plugin runs under Python 3.10+ using stdio and the standard library. The only tool is `reaper_probe`. It takes an empty object, checks for three metadata fields and returns presence flags. When all are present it returns an ephemeral comparison marker. The marker is meaningful only within one running process. It cannot authenticate a Dot or authorize any action.

Run `python -I -B adapters/Reapers-office/test_probe.py` from the repository root. The black-box test starts two clean subprocesses, negotiates the protocol and exercises discovery, two simulated chats, another workspace, malformed input, unsupported subscriptions and a forbidden command. There are no persistent identifiers, callbacks, network listeners, file tools or Office commands. Only synthetic requests have been tested.

Build a local plugin archive with `python -I -B adapters/Reapers-office/package.py`. Use the emitted ZIP only in a host which supports a local Python MCP subprocess. Its icon comes from the same source as the Office header.

## Business validation

The workspace package is private. Saving a package does not give a cloud Dot access to the owner's workstation. Before a live test, verify a dedicated approved Streamable HTTP or MCP 2.0 HTTP route and the support for MCP Events in that context. Never reuse another service's identity or endpoints. No new tunnel, public hosting or charge is included.

Keep the desktop disconnected. Verify call origin separately from callback destination. Run a harmless diagnostic in the selected Dot and a second chat of the same owner. A matching marker alone is insufficient. If a trusted provider cannot distinguish the two, leave the live route blocked. Only a verified route can proceed to a temporary subscription, a bounded question, a reply in the subscribed chat, a follow-up origin check and unsubscribe. The current diagnostic intentionally rejects all event operations.
