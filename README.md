# ⚔️ WoWOBSAutoClip (Lite Version)
[![Version](https://img.shields.io/github/v/release/Flarexi/WoWOBSAutoClip?filter=*lite*)](https://github.com/Flarexi/WoWOBSAutoClip/releases)

**Automated Combat Recorder for World of Warcraft**

This is the **Lite version** of WoWOBSAutoClip—a plug-and-play Python utility that focuses purely on **starting, stopping, and naming** your OBS Studio recordings based on boss encounters and Mythic+ runs. It has **no MKVToolNix dependency** and leaves your video container untouched (`.mkv`, `.mp4`, or any OBS output format).

## ✨ Features

* **📦 No External Tools Required:** Works purely with Python and OBS Studio—no MKVToolNix needed.
* **🌍 Universal Support:** Works with **Retail** (`_retail_`), **WoW: Forever** (`_forever_`), **Classic Progression (Cata/MoP)** (`_classic_`), **TBC Classic Anniversary** (`_anniversary_`), and **Classic Era** (`_classic_era_`). Also recognizes `_forever_*_` variants, `_classic_titan_`, legacy `_classic_anniversary_`, and PTR/Beta folders.
* **🏆 Mythic+ & Raids:** Detects run starts and boss pulls, extracts the **Key Level** for Mythic+ filenames, and records each full dungeon run as a single file.
* **🚀 Auto-Naming & Safety:** Saves files as `YYYY-MM-DD_HH-MM-SS_<EventName>_<KILL|WIPE|INCOMPLETE>.<ext>`, preserving your OBS recording format, sanitizing invalid Windows characters, avoiding overwrites on collisions, and retrying on Windows file locks.
* **🔄 Resilient Log Tailing:** Supports both `WoWCombatLog.txt` and `WoWCombatLog-*.txt`, waits cleanly when the log folder is missing or empty, follows automatic log rotation/truncation/replacement, and recovers from orphaned encounters (disconnects or reloads mid-pull).
* **🌐 Cross-Platform:** Runs on **Windows**, **macOS**, and **Linux** (with automatic OBS WebSocket reconnect handling).

## 📋 Prerequisites

1.  **OBS Studio:** [Download here](https://obsproject.com/download) (OBS 28+ with WebSocket v5 recommended, default port `4455`).
2.  **OBS WebSocket:** Ensure "WebSocket Server Settings" is enabled in OBS (Tools -> WebSocket Server Settings).
3.  **Python 3.10+:** [Download here](https://www.python.org/).

> [!IMPORTANT]
> You **must** enable **Advanced Combat Logging** in-game for Mythic+ data and accurate encounter metadata to be captured.
> *Location: Menu -> Options -> Network -> Advanced Combat Logging (Check this box).*

## 🛠️ Setup

1.  **Download** `WoWOBSAutoClip Lite.py` and `Run_WoWOBSAutoClip Lite.bat` from the `lite` branch—or `WoWOBSAutoClip.Lite.py` and `Run_WoWOBSAutoClip.Lite.bat` from the [Releases page](https://github.com/Flarexi/WoWOBSAutoClip/releases).
2.  **Configure the Script:** Open `WoWOBSAutoClip Lite.py` (or `WoWOBSAutoClip.Lite.py`) in a text editor and update the `--- 1. Configuration ---` section at the top:
    * `OBS_HOST`: OBS WebSocket host (default: `"localhost"`).
    * `OBS_PORT`: OBS WebSocket port (default: `4455`).
    * `OBS_PASSWORD`: Your OBS WebSocket password.
    * `WOW_LOG_DIRECTORY`: Path to your WoW Logs folder (e.g., `_retail_\Logs`, `_forever_\Logs`, `_classic_\Logs`, `_classic_era_\Logs`, or `_anniversary_\Logs`).
    * `STOP_DELAY_SECONDS`: How long to keep recording after an encounter ends (default: `5`).
    * `OBS_EXE_PATH`: Full path to `obs64.exe` (optional; skipped cleanly if missing or running on macOS/Linux without a configured binary).
3.  **Run the Recorder:**
    * **Windows:** Double-click `Run_WoWOBSAutoClip Lite.bat` (or `Run_WoWOBSAutoClip.Lite.bat`). It checks for Python 3.10+, installs `obs-websocket-py` if needed, and starts the monitor (works with both `WoWOBSAutoClip Lite.py` and `WoWOBSAutoClip.Lite.py`).
    * **macOS / Linux:** Install dependencies with `python3 -m pip install obs-websocket-py` and run `python3 "WoWOBSAutoClip Lite.py"`.

> [!TIP]
> Want automatic MKV chapter markers for player deaths and nested Mythic+ boss pulls? Check out the **[Full Version on `main`](https://github.com/Flarexi/WoWOBSAutoClip)** (MKVToolNix is optional there too).

## 🎮 Supported Content

| Content Type | Start Trigger | End Trigger | Filename Result |
| :--- | :--- | :--- | :--- |
| **Raid Bosses** | Encounter Start | Encounter End (or re-pull / instance change) | `KILL` / `WIPE` / `INCOMPLETE` |
| **Mythic+** | Key Inserted | Dungeon End | `KILL` / `WIPE` |
| **WoW: Forever** | Encounter Start | Encounter End (or re-pull / instance change) | `KILL` / `WIPE` / `INCOMPLETE` |
| **Classic / Anniversary** | Encounter Start | Encounter End | `KILL` / `WIPE` / `INCOMPLETE` |

### 🖥️ Console Preview
````
 --------------------------------------------------
          W o W   O B S   A u t o C l i p
 [ Lite - Raids - Mythic+ - Retail - Classic - Forever ]
 --------------------------------------------------

Starting WoWOBSAutoClip Lite...
(Keep this window open while playing!)

[SUCCESS] Monitoring WoW Logs...
(Keep this window open while playing!)
>> VERSION: 1.6.0-Lite

>> OBS is already running.
>> FULL LOG PATH: X:\World of Warcraft\_forever_\Logs\WoWCombatLog-110426_200000.txt
>> World of Warcraft: Forever (v22 | Build 1.60.1 | Project 18)
>> OBS CONNECTED successfully.
>> MONITORING ACTIVE <<

--- [ SCENARIO: RAID KILL ] ---
!!! RECORDING STARTED: Ancient of Decay
>> Waiting 5s to finalize log data...
>> FINALIZED: 2026-11-04_20-12-18_Ancient_of_Decay_KILL.mkv

--- [ SCENARIO: RAID WIPE ] ---
!!! RECORDING STARTED: Heroic Lich King
>> Waiting 5s to finalize log data...
>> FINALIZED: 2026-11-04_20-45-10_Heroic_Lich_King_WIPE.mkv

--- [ SCENARIO: MYTHIC+ ] ---
!!! RECORDING STARTED: M+ Operation: Mechagon (+15)
>> Waiting 5s to finalize log data...
>> FINALIZED: 2026-11-04_21-15-05_MPlus_Operation_Mechagon_plus15_KILL.mp4
````

## ⚖️ License
This project is open-source and free to use for the WoW community.
