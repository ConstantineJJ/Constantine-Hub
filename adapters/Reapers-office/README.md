# Reaper diagnostics · C0

## HTTP gateway 0.2.0

Preview 04 on Windows runs `gateway.py` with isolated Python 3.10–3.14 and the installed OpenAI tunnel client. Use an existing tunnel, with the intended workspace and organization selected. No public listener or installation step is required.

The Office shows polling, the first `tools/list` request and a valid `tools/call` separately. Polling does not prove installation. A list request does not prove that the client accepted the response. A client with a cached schema may call the tool without listing it again. When a private Reaper Link card already exists, try selecting it with @ in a fresh chat in the same workspace while the tunnel is active. The server list shows server names. Neither probe is a standalone server. Export the log after the attempt and before stopping the test.

1. Put the tunnel ID alone in `reaper-tunnel.id` beside ConstantineHub.exe on the local workstation. This untracked file is intentionally absent from releases. Never put a credential in it.
2. Use the existing runtime key through REAPER_CONTROL_PLANE_API_KEY or CONTROL_PLANE_API_KEY. The optional CONSTANTINE_TUNNEL_CLIENT override must be an absolute local path to the official client. The default executable is under the user's chatgpt-blender-mcp directory. No other adapter's profile is read.
3. Launch `ConstantineHub.exe --reaper-preview`. Select **Проверить туннель**. The gateway binds only to an ephemeral IPv4 loopback port and uses a random local header injected by the tunnel client. The separate health listener also uses an ephemeral loopback port. The UI checks the tunnel ID, target URL, probe, readiness and recency of polling. The gateway provides no per-user OAuth endpoint. A missing OAuth metadata URL is expected for this read-only diagnostic.
4. Only when polling works, use [ChatGPT custom MCP setup](https://developers.openai.com/plugins/deploy/connect-chatgpt) with **Tunnel** and the existing Reaper MCP tunnel in the intended workspace. Keep this connection private. Confirm that the only tool is `reaper_tunnel_probe`. The client must be running during discovery. No other tools or events should be exposed.
5. Call the tool with an empty object in the intended Dot and a control chat. Match the eight-character receipt in each reply to the Office. The three flags indicate presence of subject, organization and session. The comparison marker is meaningful only in this process. No identifiers, marker or receipt are added to exported Office history. No inbound content can control the desktop. An accepted poll, tool discovery, a matching receipt and authenticated origin are four different checks. Real commands and subscriptions remain disabled pending trusted origin evidence.
6. Export a report before stopping. Disconnect, close, parent pipe EOF and lease expiry stop the owned client. No autostart, automatic subscription or other bridge restarts. See [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).

Run `python -B -m unittest discover -s adapters/Reapers-office -p test_gateway.py -v` for offline HTTP checks. The Windows smoke program has a separate operator-initiated `--reaper-link` option for checking the real local path with the file next to the test executable. The regular tests never launch a real Reaper tunnel. Passing the opt-in test only confirms local initialization, isolation and cleanup. Read the reported network result separately.

## Legacy private plugin 0.1.0

The existing local stdio package exposes `reaper_probe` only. It cannot reach the gateway or subscribe to [MCP Events](https://developers.openai.com/plugins/build/mcp-events). Keep its identity separate. Check it with `python -I -B adapters/Reapers-office/test_probe.py` and package with `python -I -B adapters/Reapers-office/package.py`.

## Loopback integration test

The client has 45 seconds for an idle control-plane long poll. The dashboard checks local health once per second and accepts a successful poll for up to 50 seconds. A healthy local endpoint and a zero success timestamp do not prove cloud connectivity. Check the poll timeout counter if a fresh success never arrives. Restart just the Reaper diagnostic after changing the gateway file.

On Windows set REAPER_TEST_CLIENT to the official installed tunnel-client.exe and run `python -B -m unittest discover -s adapters/Reapers-office -p test_transport.py -v`. The test uses a synthetic control plane and key on loopback. It delays the initial poll for eight seconds and requires successful polling and discovery, a matching receipt and a healthy readiness check. The explicit nonempty 404 for absent OAuth metadata matters because client 0.0.9 treats an empty reply as a discovery error even when calls are working.
