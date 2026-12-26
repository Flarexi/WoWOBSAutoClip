# ⚔️ WoWOBSAutoClip
[![Version](https://img.shields.io/github/v/release/Flarexi/WoWOBSAutoClip)](https://github.com/Flarexi/WoWOBSAutoClip/releases)  
[![Version](https://img.shields.io/github/v/release/Flarexi/WoWOBSAutoClip?filter=*lite*)](https://github.com/Flarexi/WoWOBSAutoClip/releases)

**Automated Combat Recorder for World of Warcraft**

WoWOBSAutoClip is a lightweight Python utility that monitors your World of Warcraft combat log and automatically triggers OBS Studio to record your boss encounters and Mythic+ runs. It handles the annoying parts—starting, stopping, chaptering, and naming files—so you can focus on the game and review later.

## ✨ Features

* **📦 Universal Support:** Works with **Retail** (`_retail_`), **WoW: Forever** (`_forever_`), **Classic Progression (Cata/MoP)** (`_classic_`), **TBC Classic Anniversary** (`_anniversary_`), and **Classic Era** (`_classic_era_`). Also recognizes `_forever_*_` variants, `_classic_titan_`, legacy `_classic_anniversary_`, and PTR/Beta folders.
* **🏆 Mythic+:** Detects run start, extracts the **Key Level** for the filename, and records the entire run as one file.
* **📍 Smart Chapters:** Automatically adds MKV chapter markers for **Boss Pulls**, **Boss Defeated/Wipes** (nested inside Mythic+ runs), and **Player Deaths**—filtering out Hunter **Feign Death** and capturing wipe deaths that occur during the post-pull delay window.
* **🚀 Auto-Naming & Safety:** Saves files with wall-clock timestamps, sanitized boss/dungeon names, key levels, and result (**KILL** / **WIPE** / **INCOMPLETE**), avoiding overwrites on filename collisions. Non-`.mkv` recordings (e.g., `.mp4`) are safely renamed without touching the video container.
* **🔄 Resilient Log Tailing:** Supports both `WoWCombatLog.txt` and `WoWCombatLog-*.txt`, waits cleanly when the log folder is missing or empty, handles automatic log rotation/truncation/replacement, and recovers from orphaned encounters (disconnects or reloads mid-pull).
* **🌐 Cross-Platform:** Runs on **Windows**, **macOS**, and **Linux** (with automatic OBS WebSocket reconnect handling).

## 📋 Prerequisites

1.  **OBS Studio:** [Download here](https://obsproject.com/download) (OBS 28+ with WebSocket v5 recommended, default port `4455`).
2.  **OBS WebSocket:** Ensure "WebSocket Server Settings" is enabled in OBS (Tools menu).
3.  **MKVToolNix *(Optional)*:** [Download here](https://mkvtoolnix.download/) for injecting MKV chapter markers. Auto-detected on `PATH` if `MKVMERGE_CMD` is not set; if absent, recording and auto-renaming continue normally without chapters.
4.  **Python 3.10+:** [Download here](https://www.python.org/).

> [!IMPORTANT]
> You **must** enable **Advanced Combat Logging** in-game for Mythic+ data and accurate encounter/unit metadata to be captured.
> *Location: Menu -> Options -> Network -> Advanced Combat Logging (Check this box).*

## 🛠️ Setup

1.  **Download** this repository and extract it to a folder.
2.  **Configure the Script:** Open `WoWOBSAutoClip.py` in a text editor and update the `--- 1. Configuration ---` section at the top:
    * `OBS_HOST`: OBS WebSocket host (default: `"localhost"`).
    * `OBS_PORT`: OBS WebSocket port (default: `4455`).
    * `OBS_PASSWORD`: Your OBS WebSocket password.
    * `WOW_LOG_DIRECTORY`: Path to your WoW Logs folder (e.g., `_retail_\Logs`, `_forever_\Logs`, `_classic_\Logs`, `_classic_era_\Logs`, or `_anniversary_\Logs`).
    * `STOP_DELAY_SECONDS`: How long to keep recording after an encounter ends (default: `5`)—wipe deaths during this window are still captured as chapters.
    * `MKVMERGE_CMD`: Full path to `mkvmerge.exe` (optional; falls back to `mkvmerge` on `PATH`, or skips chapters if unavailable).
    * `OBS_EXE_PATH`: Full path to `obs64.exe` (optional; skipped cleanly if missing or running on macOS/Linux without a configured binary).
3.  **Run the Recorder:**
    * **Windows:** Double-click `Run_WoWOBSAutoClip.bat`. It checks for Python 3.10+, installs dependencies from `requirements.txt` if needed, and starts the monitor.
    * **macOS / Linux:** Install dependencies with `python3 -m pip install -r requirements.txt` and run `python3 WoWOBSAutoClip.py`.

> [!TIP]
> Don't want MKVToolNix or chapter markers? Check out the **[Lite Version](https://github.com/Flarexi/WoWOBSAutoClip/tree/lite)** (and **Lite** downloads on the [Releases page](https://github.com/Flarexi/WoWOBSAutoClip/releases)) for a streamlined start/stop/rename-only script.

## 🎮 Supported Content

| Content Type | Start Trigger | End Trigger | Markers |
| :--- | :--- | :--- | :--- |
| **Raid Bosses** | Encounter Start | Encounter End (or re-pull / instance change as `INCOMPLETE`) | Player Deaths (excl. Feign Death) |
| **Mythic+** | Key Inserted | Dungeon End | Nested Boss Pulls, Boss Defeated/Wipes & Player Deaths |
| **WoW: Forever** | Encounter Start | Encounter End (or re-pull / instance change as `INCOMPLETE`) | Player Deaths (excl. Feign Death) |
| **Classic / Anniversary** | Encounter Start | Encounter End | Player Deaths (excl. Feign Death) |

### 🖥️ Console Preview
````
 --------------------------------------------------
          W o W   O B S   A u t o C l i p
  [ Raids - Mythic+ - Retail - Classic - Forever ]
 --------------------------------------------------

Starting WoWOBSAutoClip...
(Keep this window open while playing!)

[SUCCESS] Monitoring WoW Logs...
(Keep this window open while playing!)
>> VERSION: 1.6.0

>> OBS is already running.
>> FULL LOG PATH: X:\World of Warcraft\_forever_\Logs\WoWCombatLog-110426_200000.txt
>> World of Warcraft: Forever (v22 | Build 1.60.1 | Project 18)
>> OBS CONNECTED successfully.
>> MONITORING ACTIVE <<

--- [ SCENARIO: RAID KILL ] ---
!!! RECORDING STARTED: Ancient of Decay
>> PLAYER DEATH: Tankname-Forever-EU (Log Sync: 34.0s)
>> Waiting 5s to finalize log data...
>> FINALIZED: 2026-11-04_20-12-18_Ancient_of_Decay_KILL.mkv

--- [ SCENARIO: RAID WIPE ] ---
!!! RECORDING STARTED: Heroic Lich King
>> PLAYER DEATH: Healername-Silvermoon-EU (Log Sync: 18.3s)
>> Waiting 5s to finalize log data...
>> FINALIZED: 2026-11-04_20-45-10_Heroic_Lich_King_WIPE.mkv

--- [ SCENARIO: MYTHIC+ ] ---
!!! RECORDING STARTED: M+ Operation: Mechagon (+15)
>> BOSS START: Tussle Tonks (Log Sync: 118.2s)
>> PLAYER DEATH: Rogue-Illidan-US (Log Sync: 142.5s)
>> BOSS DEFEATED: Tussle Tonks (Log Sync: 215.4s)
>> Waiting 5s to finalize log data...
>> FINALIZED: 2026-11-04_21-15-05_MPlus_Operation_Mechagon_plus15_KILL.mkv
````

## ⚖️ License
This project is open-source and free to use for the WoW community.
