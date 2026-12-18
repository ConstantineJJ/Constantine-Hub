# Reaper Office · P01.2 · Preview 03

Windows development branch based on ConHub 0.8.2 (7a80bff), including the Project Pulse handoff (b9eb7da). The Local Files listener fix, five existing services, update retirement rules and package version are unchanged. This branch is for review. Owner acceptance and a stable release are pending.

## Try it

Open Home in the development build. The Office is the first regular dashboard card, above the MCP services. A service recovery notice can take priority. There is no separate tab. To look at the same page alongside an existing Hub, use `ConstantineHub.exe --reaper-preview`. This explicit preview skips tray registration, the single-instance handshake, updater, polling and actions for other bridges. It uses disposable settings. Only an explicit Reaper tunnel check can start its own outbound connection. The startup screen is disconnected and the desktop is empty.

1. Choose **Тест аватара** to start a local simulation. **Проверить туннель** starts a separate diagnostic lease when locally configured.
2. Select **Показать аватар** for a click-through desktop portrait. Select **Задать тестовый вопрос** and **Ответить** for two local choices. Choose **Оставить** to keep the overlay or **Скрыть аватар** to remove it. Only the local view changes. Closing a question records a separate disposition. Only one question is allowed at a time and it expires after two minutes.
3. **Esc** hides the portrait and revokes input without removing a valid pending question. **Ctrl+Shift+F12** disconnects while ConHub has focus. No system-wide shortcuts or input hooks are installed. Home preserves state. The navigation and tray also have emergency commands.
4. DND, FOCUS and PLAYTEST combine. With any restriction or initiative disabled, a pending question uses a quiet summary until the user opens it. Disabling questions invalidates the question. No background messages or sounds are emitted.
5. Closing the Hub window, Stop Managed, exit, update and Disconnect revoke the local session. Normal minimize preserves it. Reopening from the tray does not reconnect. Disconnect clears history. **Журнал → Сохранить отчёт** explicitly writes technical entries without question text or answer content. No project data or model credentials are stored.

Files is the transfer icon next to Settings. The existing inbox action is unchanged. Diagnostics is under Settings. No adapter is registered for Reaper.

## Assets and rollback

Use the local `Reaper/Delivery_v1/preview/neutral_three_quarter.png` under the Hub root. A development build can set `CONSTANTINE_REAPER_HOME` to an absolute local Reaper folder. A missing or invalid portrait gives an hourglass fallback. The local demo also reads the optional 256 px idle_neutral_dark.gif and question_dark.gif from preview/gif for the card. The overlay still uses the transparent PNG. The GIF streams stay alive until playback stops, since GDI+ decodes subsequent frames on demand. The root Reaper folder is excluded from Git. Keep it outside the managed update package.

To roll back, close the preview and use the unchanged 0.8.2 build. Closing stops the owned diagnostic client. An optional custom MCP connection in ChatGPT is managed separately. Reject the feature branch if it is not accepted. Leave the local Reaper asset directory in place.

## C0 and subsequent work

The [transport diagnostic](../../adapters/Reapers-office/README.md) runs only on explicit request for up to 15 minutes. Its sole tool is read-only. An accepted cloud poll is separate from an observed tool call and from verified identity. A receipt can corroborate the route for one call. It does not establish a trusted Dot origin. No event capability or command is advertised.

During the Windows check, the local HTTP initialization and main channel probe succeeded. The control-plane connection to api.openai.com was denied at socket level in the restricted runner. Credentials, authenticated polling, remote discovery, Dot invocation and subscriptions remain unverified. No new tunnel was registered and no other adapter was used. Recheck on the authorized workstation with the existing tunnel selected. The old private 0.1.0 package is a different stdio probe.

- Begin with a side-effect-free diagnostic. Compare identical probes from the selected Dot and a second chat of the same owner. Deny missing or unverifiable context before revealing any local state.
- Only after that proof, expose the bounded `show_dialogue` operation. Verify a temporary subscription in the selected chat and the return of `user.reply` for two distinct choices. Verify the origin of the follow-up call. Check expiry, replay, revocation and cleanup.
- If the provider cannot distinguish the Dot, leave real calls disabled. A successful callback alone does not establish who issued the next command.

See [MCP Events](https://developers.openai.com/plugins/build/mcp-events) and [tool metadata](https://developers.openai.com/plugins/reference).

## Verification scope

Build and run `dotnet run --project apps/ConstantineHub.SmokeTests -c Release` on Windows. The tests use fixtures. Set `HUB_UI_EVIDENCE` to a disposable local output directory for screenshots. Do not publish workstation screenshots.

Local run on Windows 11 x64, SDK 10.0.116, Release with installed Desktop Runtime and offline package cache. Build completed with zero warnings and errors. The full suite exited successfully with 496 PASS lines including 54 Reaper checks with both optional clips present. Two asset-dependent checks skip without the delivery folder. The dedicated HTTP test suite passed five tests. The opt-in --reaper-link check exercised the UI, local HTTP, the Windows connection denial and cleanup. Header widths below 920 logical pixels prioritize the picker and actions over the mascot and version label. These cover expiry, quiet modes, stale answers, local permissions, tab switching, one visible overlay, close-to-tray revocation, preview disposal and minimum widths. The test run did not install the package, exercise a live Dot or perform real mouse input.

The desktop overlay is an in-process prototype. A hung UI watchdog, verified client presence, reliable remote delivery, signed subscriptions, production animation, multi-display acceptance and performance measurements are outstanding. Existing isolated P00 measurements do not certify these features in the integrated build.
