# Changelog

All notable changes to this project will be documented in this file.

## [1.6.0] - 2026-12-26
### Added
- **🌌 World of Warcraft: Forever Support:** Recognizes `_forever_` (and `_forever_*_` variants) as well as V22 `COMBAT_LOG_VERSION` headers (`BUILD_VERSION 1.60.x`, `PROJECT_ID 18`).
- **📄 Universal Log Discovery & Rotation:** Matches both `WoWCombatLog.txt` and `WoWCombatLog-*.txt` (case-insensitive), waits cleanly when the log directory is missing or empty, reads with `utf-8-sig`, and automatically follows newer rotated files, truncations, and inode replacements.
- **🖥️ Cross-Platform Support:** Platform-gated OBS process detection/launching and Windows VT ANSI enablement via `ctypes` (without spawning a shell), supporting Windows, macOS, and Linux.
- **🧩 Optional MKVToolNix Fallback:** Automatically falls back to `mkvmerge` on `PATH` when `MKVMERGE_CMD` is missing; if MKVToolNix is not installed, recording and auto-renaming continue cleanly without chapter injection.
- **🛟 Orphaned Encounter Recovery:** Finalizes an active non-M+ encounter as `INCOMPLETE` when a new `ENCOUNTER_START` arrives (e.g., disconnect/reload dropped `ENCOUNTER_END`) or on an instance-changing `ZONE_CHANGE`, without closing on mid-fight subzone changes or `COMBAT_LOG_VERSION` reloads.
- **💀 Post-Wipe Death Capture:** Continues capturing real player `UNIT_DIED` markers during the `STOP_DELAY_SECONDS` window before stopping OBS and finalizing chapters.

### Fixed
- **🚨 `ENCOUNTER_END` `fightTimeMs` Bug (Critical):** Switched from end-anchored regex to structured CSV parsing (`csv.reader`) so `success` is read from field index `4` instead of grabbing trailing `fightTimeMs` (which previously mislabeled WoW: Forever kills as `_WIPE.mkv`), while properly handling commas, apostrophes, hyphens, and Unicode in boss and player names.
- **Feign Death Filtering:** Anchored `UNIT_DIED` parsing to destination fields and ignored `unconsciousOnDeath=1` entries so Hunter Feign Death events are no longer recorded as player deaths.
- **📍 Nested M+ Boss Chapters Restored:** Fixed the v1.4.0 regression that silently skipped `ENCOUNTER_START`/`ENCOUNTER_END` events during active Mythic+ runs.
- **🛡️ Non-`.mkv` File Safety:** Checked `Path.suffix.lower() == ".mkv"` before creating `.chapters.xml` so non-`.mkv` recordings (e.g., `.mp4`) are never overwritten with XML; preserves original file extensions on rename and cleans up temporary XML/mux files in `finally:`.
- **🔒 `is_finalizing` Race Condition:** Transitions to `is_finalizing = True` synchronously under `state_lock` before spawning the stop thread, snapshots event metadata/markers safely, and resets `current_enc_id`.
- **🔌 OBS WebSocket Robustness:** Thread-safe `ObsController` for `obs-websocket-py==1.0` with a dedicated `obs_lock`, bounded request timeouts, `response.status` checks on `StartRecord`/`StopRecord`, safe `disconnect()`, legacy v4 warning, and explicit reconnect with backoff.
- **🏷️ XML Escaping & Filename Safety:** Builds `.chapters.xml` using `xml.etree.ElementTree` with XML 1.0 control-char stripping, fixes millisecond timecode rounding (clamping negative offsets from backward log timestamp jumps), routes both Raid and M+ names through `sanitize_filename()` (handling `:`, invalid Windows characters, reserved device names, and length limits), and adds collision suffixes (`_2`, `_3`, ...) in `safe_rename()`.
- **📂 Edition Detection:** Fixed TBC Classic Anniversary detection to recognize `_anniversary_` (alongside legacy `_classic_anniversary_`), plus `_classic_titan_` and PTR/Beta directory variants.
- **⏱️ Timestamp Parsing:** Supports variable fractional digits, optional timezone offsets, and yearless `%m/%d` formats with rollover handling, replacing bare `except:` blocks.
- **🪟 `Run_WoWOBSAutoClip.bat` Hardening:** Added `cd /d "%~dp0"`, replaced tab indentation with spaces, added `Forever` to banner, reliable `py -3`/`python` detection (avoiding Windows Store stub exit `9009`), `%PYTHON_CMD% -m pip install -r requirements.txt` with error checks, quoted `"%SCRIPT_NAME%"`, accurate pre-launch status output, and enforced CRLF line endings via `.gitattributes`.

### Changed
- **🏗️ Modular Single-File Refactor:** Reorganized `WoWOBSAutoClip.py` into typed, documented components (`AppConfig`, `ObsController`, `AutoClipEngine`, `LogTailer`, and pure parsing/output helpers) while keeping single-file distribution and the exact top-of-file configuration constants.
- **🧹 Repo Hygiene & Docs:** Updated `.gitignore` (`WoWCombatLog.txt`) and refreshed `README.md` (fixed version, underscore timestamp preview, removed stale startup line, documented optional MKVToolNix, and linked to the Lite edition).

## [1.5.0] - 2026-01-14
### Added
- **⏱️ Frame-Accurate Sync (MARKERFIX):** Migrated from system-time offsets to log-based timestamp synchronization. Markers and chapters are now calculated using the actual combat log time, eliminating desync regardless of PC lag or log-writing delays.

## [1.4.3] - 2026-01-08
### Added
- **🏷️ Safe rename feature:** Introduced a safe_rename function with retries to handle file locking issues during renaming after recording finalization. Enhanced error handling and logging in the delayed_stop process, and refactored related logic for clarity and robustness.

## [1.4.2] - 2026-01-04
### Changed
- **✨ Better Death Tracking:** Implemented GUID-based filtering (`Player-` prefix) to prevent NPCs like "War-God Jalak" or "Mature Egg of Ji-Kun" from appearing as player deaths.

## [1.4.1] - 2026-01-04
### Changed
- **🎨 Refined UI Layout:** Initialization sequence reordered for maximum clarity.
- **🏷️ Independent Expansion Labeling:** The game version (e.g., "World of Warcraft Classic") now appears on its own line for a more professional dashboard feel.
- **✨ Simplified Status Prompt:** Cleaned up the final `MONITORING ACTIVE` line by removing redundant tags.

## [1.4.0] - 2026-01-03
### Added
- **🎯 Expansion-Agnostic Results:** Re-engineered the `ENCOUNTER_END` logic to use end-anchored regex. This prevents the script from misidentifying "Group Size" or "Difficulty ID" as the success bit in MoP Classic where field counts vary between bosses.
- **🛡️ Recording Overlap Protection:** Added an `is_finalizing` state gate. This prevents a new recording from starting while the previous clip is still in the 5-second post-kill finalization window, avoiding potential file handle conflicts or crashes.

### Changed
- **⚙️ Strict ID Matching:** The script now pairs `ENCOUNTER_START` and `ENCOUNTER_END` by their unique numeric ID. This ensures multi-phase encounters (like Iron Qon) do not trigger multiple recording events when sub-bosses or mounts die.
- **⚡ Performance Optimization:** Combined state locks and reduced sleep-timer overhead (from 0.1s to 0.01s) to ensure the script catches events with millisecond precision during heavy combat.

## [1.3.0] - 2026-01-03
### Added
- **🏆 M+ Support:** Support for Mythic+ (Retail) and MoP-style Challenge Modes.
- **🔑 M+ Key Level Detection:** Filenames now automatically extract and include the specific key level (e.g., `+15`) from the combat log.
- **📍 Nested Boss Chapters:** While recording a dungeon run, the script now injects sub-chapters for every individual boss pull and result.
- **🛡️ Stability Fixes:** Implemented a file-handle retry loop to prevent `PermissionError` during muxing/renaming.
- **💻 Refined UI:** Updated the launcher with expansion detection (RETAIL vs CLASSIC) and improved folder path troubleshooting.
- **🌟 Universal Expansion Support:** Updated core regex to ensure compatibility with **Retail**, **Classic (Cata/MoP)**, and **TBC Anniversary** servers.
- **🌍 Global Name Handling:** Support for all global naming formats (`Name-Realm`) across all regions.

## [1.2.0] - 2026-01-02
### Added
- **🎨 ANSI Color Coding:** The console now uses colors for better readability (Green = Success, Red = Death, Cyan = Recording).
- **🖥️ Terminal UI Improvements:** Cleaned up the log output to be more professional and scannable.
- **✨ README Preview:** Added a console output example to the documentation.

## [1.0.0] - 2025-12-28
### Added
- **🚀 Initial Stable Release:** Official launch featuring auto-recording, boss-based renaming, and basic death chaptering.
