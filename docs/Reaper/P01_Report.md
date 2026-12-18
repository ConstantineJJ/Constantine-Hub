# Reaper Office · P01.1 local preview

Windows development branch based on ConHub 0.8.2 (7a80bff), including the Project Pulse handoff (b9eb7da). The Local Files listener fix, five existing services, update retirement rules and package version are unchanged. This branch is for review. Owner acceptance and a stable release are pending.

## Try it

Open Home in the development build. The Office is the first regular dashboard card, above the MCP services. A service recovery notice can take priority. There is no separate tab. To look at the same page alongside an existing Hub, use `ConstantineHub.exe --reaper-preview`. This explicit preview skips tray registration, the single-instance handshake, updater, polling and all service actions. It uses disposable settings and disables service controls. The preview has no external transport. The startup screen is disconnected and the desktop is empty.

1. Choose **Начать тест**. Only this action starts an in-memory simulation. **Проверить связь** reports the C0 block.
2. Select **Показать аватар** for a click-through desktop portrait. Select **Задать тестовый вопрос** and **Ответить** for two local choices. Choose **Оставить** to keep the overlay or **Скрыть аватар** to remove it. Only the local view changes. Closing a question records a separate disposition. Only one question is allowed at a time and it expires after two minutes.
3. **Esc** hides the portrait and revokes input without removing a valid pending question. **Ctrl+Shift+F12** disconnects while ConHub has focus. No system-wide shortcuts or input hooks are installed. Home preserves state. The navigation and tray also have emergency commands.
4. DND, FOCUS and PLAYTEST combine. With any restriction or initiative disabled, a pending question uses a quiet summary until the user opens it. Disabling questions invalidates the question. No background messages or sounds are emitted.
5. Closing the Hub window, Stop Managed, exit, update and Disconnect revoke the local session. Normal minimize preserves it. Reopening from the tray does not reconnect. Disconnect clears history. **Журнал → Сохранить отчёт** explicitly writes technical entries without question text or answer content. No project data or model credentials are stored.

Files is the folder button next to Settings. The existing inbox action is unchanged. Diagnostics is under Settings. No adapter is registered for Reaper.

## Assets and rollback

Use the local `Reaper/Delivery_v1/preview/neutral_three_quarter.png` under the Hub root. A development build can set `CONSTANTINE_REAPER_HOME` to an absolute local Reaper folder. A missing or invalid portrait gives an hourglass fallback. Only the fixed PNG is read. No Blender, GIF, texture or project source is needed. The root Reaper folder is excluded from Git. Keep it outside the managed update package.

To roll back, close the preview and use the unchanged 0.8.2 build. No migration or external connection needs to be undone. Reject the feature branch if it is not accepted. Leave the local Reaper asset directory in place.

## C0 and subsequent work

The live route is **blocked**. The app does not open a port, install a plugin, authorize a user, start a tunnel, subscribe to events or contact a model. A private diagnostic and a temporary subscription were authorized within the existing infrastructure. The [local probe](../../adapters/Reapers-office/README.md) runs over stdio. No dedicated remote HTTP route has been verified. Verify the signed-in user, organization, device, selected Dot context and the trusted origin of the call separately. A session correlation value by itself is insufficient.

- Begin with a side-effect-free diagnostic. Compare identical probes from the selected Dot and a second chat of the same owner. Deny missing or unverifiable context before revealing any local state.
- Only after that proof, expose the bounded `show_dialogue` operation. Verify a temporary subscription in the selected chat and the return of `user.reply` for two distinct choices. Verify the origin of the follow-up call. Check expiry, replay, revocation and cleanup.
- If the provider cannot distinguish the Dot, leave real calls disabled. A successful callback alone does not establish who issued the next command.

See [MCP Events](https://developers.openai.com/plugins/build/mcp-events) and [tool metadata](https://developers.openai.com/plugins/reference).

## Verification scope

Build and run `dotnet run --project apps/ConstantineHub.SmokeTests -c Release` on Windows. The tests use fixtures. Set `HUB_UI_EVIDENCE` to a disposable local output directory for screenshots. Do not publish workstation screenshots.

Local run on Windows 11 x64, SDK 10.0.116, Release with installed Desktop Runtime and offline package cache. Build completed with zero warnings and errors. The full suite exited successfully with 489 PASS lines, including 47 Reaper checks. Header widths below 920 logical pixels prioritize the picker and actions over the mascot and version label. These cover expiry, quiet modes, stale answers, local permissions, tab switching, one visible overlay, close-to-tray revocation, preview disposal and minimum widths. The test run did not install the package, exercise a live Dot or perform real mouse input.

The desktop overlay is an in-process prototype. A hung UI watchdog, verified client presence, reliable remote delivery, signed subscriptions, production animation, multi-display acceptance and performance measurements are outstanding. Existing isolated P00 measurements do not certify these features in the integrated build.
