# Create a Room in `pepper tui`

- **Date:** 2026-12-26
- **Status:** Implemented

## Summary

Adds room creation inside `pepper tui` so users can start a solo room (themselves and Pepper) or invite contacts without leaving the terminal interface to run `pepper rooms create`.

Two entry points open the two-field modal (`NewRoomScreen`):

- Pressing capital `N` (a non-priority binding shown in the footer as `N New room`, yielding to any focused text input or modal).
- Selecting the `+ New room` button in the sidebar between `Notes` and `Pepper` (replacing the divider rule with symmetric vertical spacing once rooms load).

## Architecture & Key Decisions

1. **Shared pure module (`src/pepper_cli/room_create.py`):** Extracts pure validation (`validate_room_name`), direct-handle detection (`is_direct_handle`, `PHONE_PATTERN`), case-insensitive exact/unique-prefix matching (`match_by_name`, `resolve_contact_token`), `PRE_SEND_ERRORS` (including `httpx.ProxyError`), exception classification (`classify_create_exception`), response parsing (`parse_create_response`), and error formatting (`format_contact_error`, `room_create_unconfirmed_message`). Both `cli.py` and `tui/` import it, and `tui/app.py`'s `_NOT_SENT` reuses `PRE_SEND_ERRORS`.
2. **Reversed two-field modal (`NewRoomScreen`):** First field is optional comma-separated contacts (`#room-contacts-input`, focused on mount; `Enter` advances focus to the name field). Second field is required trimmed room name (`#room-name-input`, no client-side `max_length` cap; `Enter` submits). Blank comma segments and more than 20 entries are rejected inline before any HTTP call. Exact trimmed tokens and resolved handles are deduplicated preserving order. Contact resolution stops at the first failing contact.
3. **Zero retries & CLI error parity:** Creation runs through `_ON_DEMAND` loop `"newroom"` with `_interval("newroom") -> None`. `httpx.ProxyError` and HTTP `1xx`/`3xx`/`4xx` (including `429`) are retry-safe (`"pre_send"`), keeping both inputs intact inside `NewRoomScreen`. `httpx.PoolTimeout`, post-send transport errors, `5xx`, unreadable `2xx`, `ValueError`/`JSONDecodeError`, and missing/blank `group_id` are `"unconfirmed"`. HTTP `401` and `426` propagate to `fail_fatal` / `_upgrade_required` and pop `NewRoomScreen`.
4. **Unconfirmed handling & rail reconciliation:** On an unconfirmed outcome, `NewRoomScreen` closes immediately, shows a persistent `#notice` warning and `notify(..., severity="warning", markup=False)`, forces an immediate full rail refresh (`_force_rail_refresh()`, overriding backoff and marking in-flight polls dirty), and waits for `update.full >= target_full` with `skipped == 0`. Newly arrived rooms matching the trimmed name (against the pre-POST `group_id` snapshot) are offered via `ConfirmScreen` (single match) or `PickerScreen` (multiple matches) without auto-navigating — or via notification if focus is in `Composer` or an unrelated modal.
5. **Direct `topic_id` navigation (with single fallback GET):** Target servers return `topic_id` alongside `group_id`, `display_name`, and `created` (upstream docs issue: [Vycari/pepper-cli#562](https://github.com/Vycari/pepper-cli/issues/562)). When present, the TUI opens `Conversation(group_id, topic_id)` directly without an extra lookup, displays a provisional header until the rail contains `group_id`, selects the topic row once `refresh_chrome()` renders it, moves focus to `self.composer`, and refreshes the rail. When `topic_id` is `null` or missing, `poller.create_room` performs one fallback `GET /api/v1/groups/{group_id}/topics` and uses `group.default_topic_id` if present. If that request fails (other than 401/426, which stay fatal) or also lacks an ID, the room is kept as created (modal closes, rail refreshes, warning names the room and `group_id`, no POST retry).
6. **`created: false` parity:** Emits `"That conversation already existed."` (`markup=False`) and, if `group_id` is still absent after `update.full >= target_full`, notifies that it may be archived and clears its provisional header name.
7. **Sidebar gating & degradation:** Controlled by `state.new_room_state(groups_loaded, groups_enabled, groups_degraded, fatal)`. Hidden before the first groups response (`_groups_loaded`), when rooms are disabled, or when `fatal`. While `groups_degraded` is `True`, `+ New room` remains visible dimmed with `" (unavailable)"` and pressing it or `N` notifies `"Rooms are temporarily unavailable."`. `_binding_signature()` includes `_groups_loaded` and `groups_degraded`.
8. **Busy dismissal & sanitization:** `Esc` is blocked while busy (`"Checking contacts…"` / `"Creating room…"`) until the request finishes. All server- and user-originated strings in `NewRoomScreen` and `ConfirmScreen` render as Rich `Text` through `sanitize_line`, and every `notify(...)` call passes `markup=False`.

## Non-Goals

- Server-side `Idempotency-Key` on `POST /api/v1/groups` or hand-editing `contracts/api-v1.openapi.json`.
- Live debounced contact autocomplete dropdown or cross-submit contact cache.
- Renaming, archiving, deleting, or managing members inside `pepper tui`.
- Adding a `"New room"` entry to `Ctrl+K` (`JumpScreen`).

## Risks & Limits

- Without server-side `Idempotency-Key`, unconfirmed duplicate prevention relies on warning + rail reconciliation; name-based diffing can match an unrelated room created simultaneously with the same name.
- Contact lookups run sequentially (capped at 20 entries).
- `"@" in person` treats strings like `"@sam"` or bare `"@"` as direct handles sent straight to the server.
- Rooms with `created: false` that are archived omit themselves from active listings, triggering the archived notice.
