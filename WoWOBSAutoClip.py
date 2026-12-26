"""WoWOBSAutoClip: Automatic OBS Studio recording and MKV chaptering from WoW combat logs."""

from __future__ import annotations

import codecs
import contextlib
import csv
import ctypes
import errno
import logging
import os
import re
import shutil
import stat as stat_mod
import subprocess
import tempfile
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from obswebsocket import obsws, requests
from obswebsocket.exceptions import ConnectionFailure, MessageTimeout, ObjectError
from websocket import WebSocketException

# --- 1. Configuration ---
OBS_HOST = "localhost"
OBS_PORT = 4455
OBS_PASSWORD = "your_obs_password"
# Examples: _retail_, _forever_, _classic_, _classic_era_, _anniversary_
WOW_LOG_DIRECTORY = r"C:\Path\To\World of Warcraft\_retail_\Logs"  # or _forever_/_classic_
STOP_DELAY_SECONDS = 5
MKVMERGE_CMD = r"C:\Program Files\MKVToolNix\mkvmerge.exe"
OBS_EXE_PATH = r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"

APP_VERSION = "1.6.0"

logger = logging.getLogger(__name__)


# --- 2. ANSI Colors ---
class Color:
    """ANSI terminal escape codes for readable console output."""

    GREEN = "\033[92m"
    RED = "\033[91m"
    YELLOW = "\033[93m"
    CYAN = "\033[96m"
    BOLD = "\033[1m"
    END = "\033[0m"


def enable_ansi_colors() -> bool:
    """Enable virtual terminal ANSI color processing on Windows without spawning a shell."""
    if os.name != "nt":
        return True
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        kernel32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetConsoleMode.restype = wintypes.BOOL
        kernel32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.SetConsoleMode.restype = wintypes.BOOL

        std_output_handle = wintypes.DWORD(-11)
        enable_vt_processing = 0x0004
        handle = kernel32.GetStdHandle(std_output_handle)
        if not handle or handle == ctypes.c_void_p(-1).value:
            return False
        mode = wintypes.DWORD()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | enable_vt_processing))
    except (AttributeError, OSError, ValueError):
        return False


# --- 3. Constants & Patterns ---
DEFAULT_UNKNOWN_EVENT = "Unknown_Event"
_LOG_SEPARATOR = "  "
_MIDNIGHT_ROLLOVER_THRESHOLD_SECONDS = -43200.0
_YEAR_ROLLOVER_DAYS = 180

_RELEVANT_EVENT_PREFIXES = frozenset(
    {
        "COMBAT_LOG_VERSION",
        "ENCOUNTER_START",
        "ENCOUNTER_END",
        "CHALLENGE_MODE_START",
        "CHALLENGE_MODE_END",
        "ZONE_CHANGE",
        "UNIT_DIED",
    }
)
_VALID_RESULTS = frozenset({"0", "1"})

_PLAYER_GUID_RE = re.compile(r"^Player-[0-9A-Za-z-]+$")
_COMBAT_LOG_FILE_RE = re.compile(r"^WoWCombatLog(?:-[^/\\]+)?\.txt$", re.IGNORECASE)
_FOREVER_VARIANT_RE = re.compile(r"^_forever_([a-z0-9]+(?:_[a-z0-9]+)*)_$", re.IGNORECASE)
_PATH_SPLIT_RE = re.compile(r"[\\/]+")
_INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_INVALID_XML_CHARS_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]"
)
_LOG_TIME_RE = re.compile(
    r"^(?P<month>\d{1,2})/(?P<day>\d{1,2})(?:/(?P<year>\d{4}))?"
    r"\s+(?P<hour>\d{1,2}):(?P<minute>\d{2}):(?P<second>\d{2})"
    r"(?:\.(?P<frac>\d+))?"
    r"(?:\s*(?P<tz>Z|[+-]\d{2}:?\d{2}))?$",
    re.IGNORECASE,
)

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

_PROJECT_ID_EDITIONS: dict[int, str] = {
    2: "World of Warcraft Classic Era",
    5: "World of Warcraft Anniversary",
    11: "World of Warcraft WotLK Classic",
    14: "World of Warcraft Cataclysm Classic",
    18: "World of Warcraft: Forever",
    19: "World of Warcraft Mists of Pandaria Classic",
}

_HARDLINK_UNSUPPORTED_ERRNOS = frozenset(
    {
        errno.EPERM,
        errno.EACCES,
        errno.ENOSYS,
        errno.EOPNOTSUPP,
        errno.EXDEV,
    }
)

_OBS_RECONNECT_EXCEPTIONS = (
    ConnectionFailure,
    ObjectError,
    WebSocketException,
    OSError,
    ValueError,
    KeyError,
    RuntimeError,
    AttributeError,
)
_OBS_EXCEPTIONS = (*_OBS_RECONNECT_EXCEPTIONS, MessageTimeout)


# --- 4. Data Models ---
@dataclass(frozen=True)
class AppConfig:
    """Runtime configuration populated from module constants or tests."""

    obs_host: str = OBS_HOST
    obs_port: int = OBS_PORT
    obs_password: str = OBS_PASSWORD
    wow_log_directory: str = WOW_LOG_DIRECTORY
    stop_delay_seconds: float = STOP_DELAY_SECONDS
    mkvmerge_cmd: str = MKVMERGE_CMD
    obs_exe_path: str = OBS_EXE_PATH
    obs_timeout_seconds: float = 10.0
    poll_interval_seconds: float = 0.01
    rotation_check_interval_seconds: float = 1.0
    directory_wait_interval_seconds: float = 2.0
    post_stop_flush_seconds: float = 2.0
    rename_retries: int = 5
    rename_retry_delay_seconds: float = 1.0
    freshness_warning_minutes: float = 10.0


@dataclass(frozen=True)
class CombatLogHeader:
    """Parsed COMBAT_LOG_VERSION header emitted at session start and mid-log reloads."""

    timestamp: datetime | None
    version: int | None
    advanced_log_enabled: str | None
    build_version: str | None
    project_id: int | None


@dataclass(frozen=True)
class EncounterStartEvent:
    """Parsed ENCOUNTER_START event."""

    timestamp: datetime | None
    enc_id: str
    boss_name: str
    difficulty_id: str | None = None
    group_size: str | None = None
    instance_id: str | None = None


@dataclass(frozen=True)
class EncounterEndEvent:
    """Parsed ENCOUNTER_END event with result strictly validated as '0' or '1'."""

    timestamp: datetime | None
    enc_id: str
    boss_name: str
    difficulty_id: str | None
    group_size: str | None
    result: str
    fight_time_ms: int | None = None


@dataclass(frozen=True)
class ChallengeModeStartEvent:
    """Parsed CHALLENGE_MODE_START event for Mythic+ runs."""

    timestamp: datetime | None
    zone_name: str
    instance_id: str | None
    challenge_mode_id: str | None
    key_level: str
    affix_ids: str | None = None


@dataclass(frozen=True)
class ChallengeModeEndEvent:
    """Parsed CHALLENGE_MODE_END event for Mythic+ runs."""

    timestamp: datetime | None
    instance_id: str
    result: str
    extra_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class ZoneChangeEvent:
    """Parsed ZONE_CHANGE event."""

    timestamp: datetime | None
    instance_id: str
    zone_name: str
    difficulty_id: str | None = None


@dataclass(frozen=True)
class PlayerDeathEvent:
    """Parsed UNIT_DIED event for a real player death (Feign Death excluded)."""

    timestamp: datetime | None
    dest_guid: str
    dest_name: str
    unconscious_on_death: str | None = None


LogEvent = (
    CombatLogHeader
    | EncounterStartEvent
    | EncounterEndEvent
    | ChallengeModeStartEvent
    | ChallengeModeEndEvent
    | ZoneChangeEvent
    | PlayerDeathEvent
)


class ObsBackend(Protocol):
    """Minimal protocol required by AutoClipEngine to control OBS recording."""

    def start_recording(self, event_name: str = "") -> bool: ...

    def stop_recording(self) -> str | None: ...


# --- 5. Pure Parsing & Edition Helpers ---
def _safe_int(value: str | None) -> int | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    try:
        return int(stripped)
    except ValueError:
        return None


def _parse_tz_offset(tz_str: str | None) -> timezone | None:
    if not tz_str:
        return None
    if tz_str.upper() == "Z":
        return timezone.utc
    sign = 1 if tz_str[0] == "+" else -1
    digits = tz_str[1:].replace(":", "")
    if len(digits) != 4:
        raise ValueError(f"Invalid timezone offset: {tz_str}")
    hours = int(digits[:2])
    minutes = int(digits[2:])
    if hours >= 24 or minutes >= 60:
        raise ValueError(f"Timezone offset out of range: {tz_str}")
    return timezone(timedelta(hours=sign * hours, minutes=sign * minutes))


def _resolve_yearless_datetime(
    month: int,
    day: int,
    hour: int,
    minute: int,
    second: int,
    microsecond: int,
    tzinfo: timezone | None,
    reference_time: datetime | None,
) -> datetime | None:
    ref = reference_time if reference_time is not None else datetime.now()
    ref_naive = ref.replace(tzinfo=None)
    candidate_years = (ref.year, ref.year - 1, ref.year + 1)

    base: datetime | None = None
    for year in candidate_years:
        try:
            candidate = datetime(year, month, day, hour, minute, second, microsecond)
        except ValueError:
            continue
        delta = candidate - ref_naive
        if year == ref.year:
            if delta > timedelta(days=_YEAR_ROLLOVER_DAYS):
                try:
                    base = datetime(ref.year - 1, month, day, hour, minute, second, microsecond)
                except ValueError:
                    base = candidate
            elif delta < -timedelta(days=_YEAR_ROLLOVER_DAYS):
                try:
                    base = datetime(ref.year + 1, month, day, hour, minute, second, microsecond)
                except ValueError:
                    base = candidate
            else:
                base = candidate
            break
        # Fallback for Feb 29 when ref.year is not a leap year.
        if abs(delta) <= timedelta(days=367):
            base = candidate
            break

    if base is None:
        return None
    return base.replace(tzinfo=tzinfo) if tzinfo is not None else base


def parse_log_time(time_str: str, reference_time: datetime | None = None) -> datetime | None:
    """Parse a WoW combat log timestamp into a datetime.

    Supports full-year timestamps (``%m/%d/%Y %H:%M:%S(.%f)``), optional timezone
    suffixes (``Z``, ``±HH:MM``, ``±HHMM``), and yearless ``%m/%d %H:%M:%S(.%f)``
    timestamps using ``reference_time`` for year and Dec 31 -> Jan 1 rollover.
    Fractional seconds longer than 6 digits are truncated to microseconds.
    """
    match = _LOG_TIME_RE.fullmatch(time_str.strip())
    if not match:
        return None

    try:
        month = int(match.group("month"))
        day = int(match.group("day"))
        hour = int(match.group("hour"))
        minute = int(match.group("minute"))
        second = int(match.group("second"))
        frac = match.group("frac") or ""
        microsecond = int(frac[:6].ljust(6, "0")) if frac else 0
        tzinfo = _parse_tz_offset(match.group("tz"))
        year_str = match.group("year")
        if year_str is not None:
            return datetime(int(year_str), month, day, hour, minute, second, microsecond, tzinfo)
    except ValueError:
        return None

    return _resolve_yearless_datetime(
        month, day, hour, minute, second, microsecond, tzinfo, reference_time
    )


def apply_midnight_rollover(start_time: datetime, current_time: datetime) -> datetime:
    """Advance ``current_time`` by one day when a same-date timestamp wraps past midnight."""
    start_cmp, current_cmp = _align_tz_for_diff(start_time, current_time)
    if (current_cmp - start_cmp).total_seconds() < _MIDNIGHT_ROLLOVER_THRESHOLD_SECONDS:
        return current_time + timedelta(days=1)
    return current_time


def _align_tz_for_diff(start_time: datetime, current_time: datetime) -> tuple[datetime, datetime]:
    if (start_time.tzinfo is None) != (current_time.tzinfo is None):
        return start_time.replace(tzinfo=None), current_time.replace(tzinfo=None)
    return start_time, current_time


def compute_log_offset(
    start_time: datetime | None,
    current_time: datetime | None,
    *,
    allow_midnight_rollover: bool = True,
) -> float:
    """Compute a non-negative chapter offset in seconds from two combat log timestamps.

    Backward timestamp jumps caused by WoW's buffered log flushing are clamped to ``0.0``.
    If ``allow_midnight_rollover`` is True and both timestamps share the same calendar date
    with a delta below -12 hours, a single-day midnight wrap is applied.
    """
    if start_time is None or current_time is None:
        return 0.0
    adjusted = current_time
    if allow_midnight_rollover and current_time.date() == start_time.date():
        adjusted = apply_midnight_rollover(start_time, current_time)
    start_cmp, adjusted_cmp = _align_tz_for_diff(start_time, adjusted)
    return max(0.0, (adjusted_cmp - start_cmp).total_seconds())


def _parse_csv_fields(payload: str) -> list[str] | None:
    try:
        return next(csv.reader([payload]))
    except (csv.Error, StopIteration):
        logger.warning("Failed to parse combat log CSV payload: %r", payload)
        return None


def _parse_combat_log_header(
    timestamp: datetime | None, fields: list[str]
) -> CombatLogHeader | None:
    if not fields:
        return None
    version = _safe_int(fields[0])
    kv: dict[str, str] = {}
    for idx in range(1, len(fields) - 1, 2):
        kv[fields[idx].strip().upper()] = fields[idx + 1].strip()
    return CombatLogHeader(
        timestamp=timestamp,
        version=version,
        advanced_log_enabled=kv.get("ADVANCED_LOG_ENABLED"),
        build_version=kv.get("BUILD_VERSION"),
        project_id=_safe_int(kv.get("PROJECT_ID")),
    )


def _parse_encounter_start(
    timestamp: datetime | None, fields: list[str]
) -> EncounterStartEvent | None:
    if len(fields) < 2:
        logger.warning("Ignoring malformed ENCOUNTER_START with %d fields", len(fields))
        return None
    enc_id = fields[0].strip()
    boss_name = fields[1]
    if not enc_id or not boss_name:
        logger.warning("Ignoring malformed ENCOUNTER_START: %r", fields)
        return None
    difficulty_id = fields[2].strip() if len(fields) > 2 else None
    group_size = fields[3].strip() if len(fields) > 3 else None
    instance_id = fields[4].strip() if len(fields) > 4 and fields[4].strip() else None
    return EncounterStartEvent(
        timestamp=timestamp,
        enc_id=enc_id,
        boss_name=boss_name,
        difficulty_id=difficulty_id,
        group_size=group_size,
        instance_id=instance_id,
    )


def _parse_encounter_end(timestamp: datetime | None, fields: list[str]) -> EncounterEndEvent | None:
    if len(fields) < 5:
        logger.warning("Ignoring malformed ENCOUNTER_END with %d fields", len(fields))
        return None
    enc_id = fields[0].strip()
    boss_name = fields[1]
    result = fields[4].strip()
    if not enc_id or not boss_name or result not in _VALID_RESULTS:
        logger.warning(
            "Ignoring malformed ENCOUNTER_END (enc_id=%r, boss_name=%r, result=%r)",
            enc_id,
            boss_name,
            result,
        )
        return None
    difficulty_id = fields[2].strip() if fields[2].strip() else None
    group_size = fields[3].strip() if fields[3].strip() else None
    fight_time_ms = _safe_int(fields[5]) if len(fields) > 5 else None
    return EncounterEndEvent(
        timestamp=timestamp,
        enc_id=enc_id,
        boss_name=boss_name,
        difficulty_id=difficulty_id,
        group_size=group_size,
        result=result,
        fight_time_ms=fight_time_ms,
    )


def _parse_challenge_mode_start(
    timestamp: datetime | None, fields: list[str]
) -> ChallengeModeStartEvent | None:
    if len(fields) < 4:
        logger.warning("Ignoring malformed CHALLENGE_MODE_START with %d fields", len(fields))
        return None
    zone_name = fields[0]
    key_level = fields[3].strip()
    if not zone_name or not key_level.isdigit():
        logger.warning(
            "Ignoring malformed CHALLENGE_MODE_START (zone=%r, key_level=%r)", zone_name, key_level
        )
        return None
    instance_id = fields[1].strip() or None
    challenge_mode_id = fields[2].strip() or None
    affix_ids = ",".join(fields[4:]) if len(fields) > 4 else None
    return ChallengeModeStartEvent(
        timestamp=timestamp,
        zone_name=zone_name,
        instance_id=instance_id,
        challenge_mode_id=challenge_mode_id,
        key_level=key_level,
        affix_ids=affix_ids,
    )


def _parse_challenge_mode_end(
    timestamp: datetime | None, fields: list[str]
) -> ChallengeModeEndEvent | None:
    if len(fields) < 2:
        logger.warning("Ignoring malformed CHALLENGE_MODE_END with %d fields", len(fields))
        return None
    instance_id = fields[0].strip()
    result = fields[1].strip()
    if result not in _VALID_RESULTS:
        logger.warning(
            "Ignoring malformed CHALLENGE_MODE_END (instance_id=%r, result=%r)", instance_id, result
        )
        return None
    return ChallengeModeEndEvent(
        timestamp=timestamp,
        instance_id=instance_id,
        result=result,
        extra_fields=tuple(fields[2:]),
    )


def _parse_zone_change(timestamp: datetime | None, fields: list[str]) -> ZoneChangeEvent | None:
    if len(fields) < 2:
        logger.warning("Ignoring malformed ZONE_CHANGE with %d fields", len(fields))
        return None
    instance_id = fields[0].strip()
    zone_name = fields[1]
    difficulty_id = fields[2].strip() if len(fields) > 2 and fields[2].strip() else None
    return ZoneChangeEvent(
        timestamp=timestamp,
        instance_id=instance_id,
        zone_name=zone_name,
        difficulty_id=difficulty_id,
    )


def _parse_unit_died(timestamp: datetime | None, fields: list[str]) -> PlayerDeathEvent | None:
    if len(fields) < 6:
        return None
    dest_guid = fields[4].strip()
    if not _PLAYER_GUID_RE.fullmatch(dest_guid):
        return None
    dest_name = fields[5]
    if not dest_name:
        return None
    unconscious = fields[8].strip() if len(fields) > 8 else None
    if unconscious == "1":
        # Hunter Feign Death emits UNIT_DIED with unconsciousOnDeath=1.
        return None
    return PlayerDeathEvent(
        timestamp=timestamp,
        dest_guid=dest_guid,
        dest_name=dest_name,
        unconscious_on_death=unconscious,
    )


def parse_log_line(line: str, *, reference_time: datetime | None = None) -> LogEvent | None:
    """Parse one WoW combat log line into a typed event, or ``None`` if irrelevant/malformed.

    Uses a fast string prefix check before invoking ``csv.reader`` or timestamp parsing
    so high-volume combat events incur minimal overhead.
    """
    cleaned = line.lstrip("\ufeff").rstrip("\r\n")
    sep_idx = cleaned.find(_LOG_SEPARATOR)
    if sep_idx == -1:
        return None
    payload = cleaned[sep_idx + len(_LOG_SEPARATOR) :]
    comma_idx = payload.find(",")
    if comma_idx == -1:
        return None
    event_name = payload[:comma_idx]
    if event_name not in _RELEVANT_EVENT_PREFIXES:
        return None

    timestamp = parse_log_time(cleaned[:sep_idx], reference_time=reference_time)
    fields = _parse_csv_fields(payload[comma_idx + 1 :])
    if fields is None:
        return None

    if event_name == "ENCOUNTER_START":
        return _parse_encounter_start(timestamp, fields)
    if event_name == "ENCOUNTER_END":
        return _parse_encounter_end(timestamp, fields)
    if event_name == "UNIT_DIED":
        return _parse_unit_died(timestamp, fields)
    if event_name == "CHALLENGE_MODE_START":
        return _parse_challenge_mode_start(timestamp, fields)
    if event_name == "CHALLENGE_MODE_END":
        return _parse_challenge_mode_end(timestamp, fields)
    if event_name == "ZONE_CHANGE":
        return _parse_zone_change(timestamp, fields)
    if event_name == "COMBAT_LOG_VERSION":
        return _parse_combat_log_header(timestamp, fields)
    return None


def _detect_edition_from_path(log_path: str | Path) -> str | None:
    segments = [seg.lower() for seg in _PATH_SPLIT_RE.split(str(log_path)) if seg]
    for seg in reversed(segments):
        if seg == "_forever_":
            return "World of Warcraft: Forever"
        variant_match = _FOREVER_VARIANT_RE.fullmatch(seg)
        if variant_match:
            raw_variant = variant_match.group(1)
            variant = (
                raw_variant.upper()
                if raw_variant in {"ptr", "xptr"}
                else raw_variant.replace("_", " ").title()
            )
            return f"World of Warcraft: Forever ({variant})"
        if seg in {"_anniversary_", "_classic_anniversary_"}:
            return "World of Warcraft Anniversary"
        if seg == "_classic_era_":
            return "World of Warcraft Classic Era"
        if seg == "_classic_titan_":
            return "World of Warcraft Classic Titanforge"
        if seg == "_classic_ptr_":
            return "World of Warcraft Classic (PTR)"
        if seg == "_classic_beta_":
            return "World of Warcraft Classic (Beta)"
        if seg == "_classic_":
            return "World of Warcraft Classic"
        if seg == "_xptr_":
            return "World of Warcraft Retail (XPTR)"
        if seg == "_ptr_":
            return "World of Warcraft Retail (PTR)"
        if seg == "_beta_":
            return "World of Warcraft Retail (Beta)"
        if seg == "_retail_":
            return "World of Warcraft Retail"
    return None


def detect_wow_edition(
    log_path: str | Path,
    header: CombatLogHeader | None = None,
) -> str:
    """Detect the WoW edition from ``COMBAT_LOG_VERSION`` metadata and folder path segments.

    Header metadata takes priority when present: ``BUILD_VERSION`` starting with ``1.60.``
    or ``PROJECT_ID == 18`` identifies World of Warcraft: Forever. Path-segment matching
    acts as fallback and preserves PTR/Beta/Test qualifiers.
    """
    path_edition = _detect_edition_from_path(log_path)

    if header is not None:
        is_forever_build = bool(header.build_version and header.build_version.startswith("1.60."))
        if is_forever_build or header.project_id == 18:
            if path_edition and path_edition.startswith("World of Warcraft: Forever ("):
                return path_edition
            return "World of Warcraft: Forever"
        if header.project_id in _PROJECT_ID_EDITIONS:
            if path_edition and (
                path_edition == "World of Warcraft Classic Titanforge"
                or path_edition.endswith((" (PTR)", " (Beta)", " (XPTR)"))
            ):
                return path_edition
            return _PROJECT_ID_EDITIONS[header.project_id]
        if header.project_id == 1:
            return path_edition or "World of Warcraft Retail"
        if header.project_id is not None and path_edition is None:
            return f"World of Warcraft (Project {header.project_id})"

    return path_edition or "World of Warcraft Retail"


# --- 6. Output, XML, MKV & File Helpers ---
def sanitize_filename(name: str, max_length: int = 120) -> str:
    """Convert an arbitrary encounter or zone name into a safe cross-platform filename stem."""
    normalized = unicodedata.normalize("NFC", name)
    cleaned = _INVALID_FILENAME_CHARS_RE.sub("", normalized)
    cleaned = re.sub(r"[^\w\s.-]", "", cleaned)
    cleaned = cleaned.strip(" .")
    cleaned = re.sub(r"[\s_]+", "_", cleaned)
    cleaned = cleaned.strip("._")
    if max_length > 0 and len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip(" ._-")
    if not cleaned:
        return DEFAULT_UNKNOWN_EVENT
    stem = cleaned.split(".", 1)[0].rstrip(" .").upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
        if max_length > 0 and len(cleaned) > max_length:
            cleaned = cleaned[:max_length].rstrip(" ._-") or DEFAULT_UNKNOWN_EVENT
    return cleaned


def format_mkv_timecode(offset_seconds: float) -> str:
    """Format a non-negative offset in seconds as an MKV timecode (``HH:MM:SS.mmm``)."""
    total_ms = round(max(0.0, offset_seconds) * 1000)
    total_seconds, ms = divmod(total_ms, 1000)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{ms:03d}"


def build_chapters_xml(markers: Sequence[tuple[float, str]]) -> str:
    """Build a UTF-8 Matroska chapters XML string with proper escaping."""
    chapters = ET.Element("Chapters")
    edition = ET.SubElement(chapters, "EditionEntry")
    for offset, label in markers:
        atom = ET.SubElement(edition, "ChapterAtom")
        display = ET.SubElement(atom, "ChapterDisplay")
        chapter_string = ET.SubElement(display, "ChapterString")
        chapter_string.text = _INVALID_XML_CHARS_RE.sub("", label)
        time_start = ET.SubElement(atom, "ChapterTimeStart")
        time_start.text = format_mkv_timecode(offset)
    ET.indent(chapters, space="  ")
    return ET.tostring(chapters, encoding="utf-8", xml_declaration=True).decode("utf-8") + "\n"


def resolve_mkvmerge_cmd(configured: str) -> str | None:
    """Resolve ``mkvmerge`` from the configured path or ``PATH``, returning ``None`` if absent."""
    cfg = configured.strip() if configured else ""
    if cfg:
        cfg_path = Path(cfg)
        if cfg_path.is_file() and (os.name == "nt" or os.access(cfg_path, os.X_OK)):
            return str(cfg_path)
        found_cfg = shutil.which(cfg)
        if found_cfg:
            return found_cfg
    return shutil.which("mkvmerge")


def _replace_with_retries(
    src: Path,
    dst: Path,
    *,
    retries: int = 5,
    retry_delay: float = 0.5,
    sleeper: Callable[[float], None] = time.sleep,
) -> None:
    attempts = max(1, retries)
    for attempt in range(attempts):
        try:
            src.replace(dst)
            return
        except OSError:
            if attempt >= attempts - 1:
                raise
            if retry_delay > 0:
                sleeper(retry_delay)


def mux_chapters(
    video_path: str | Path,
    markers: Sequence[tuple[float, str]],
    mkvmerge_cmd: str | None,
    *,
    replace_retries: int = 5,
    replace_retry_delay: float = 0.5,
    sleeper: Callable[[float], None] = time.sleep,
    printer: Callable[[str], None] = print,
) -> Path:
    """Mux chapter markers into an MKV video file, cleaning up temporary files."""
    path = Path(video_path)
    if not markers:
        return path
    if path.suffix.lower() != ".mkv":
        printer(
            f"{Color.YELLOW}!! Skipping chapter muxing for non-MKV file: {path.name}{Color.END}"
        )
        return path
    if not mkvmerge_cmd:
        printer(
            f"{Color.YELLOW}>> mkvmerge unavailable; skipping chapter muxing for "
            f"{path.name}.{Color.END}"
        )
        return path

    xml_path: Path | None = None
    temp_out: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.stem}_",
            suffix=".chapters.xml",
            delete=False,
        ) as xml_file:
            xml_path = Path(xml_file.name)
            xml_file.write(build_chapters_xml(markers))

        with tempfile.NamedTemporaryFile(
            dir=path.parent,
            prefix=f".{path.stem}_",
            suffix="_mux.mkv",
            delete=False,
        ) as out_file:
            temp_out = Path(out_file.name)

        result = subprocess.run(
            [mkvmerge_cmd, "-o", str(temp_out), "--chapters", str(xml_path), str(path)],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode == 0 or (
            result.returncode == 1 and temp_out.is_file() and temp_out.stat().st_size > 0
        ):
            if result.returncode == 1:
                detail = (result.stderr or result.stdout or "").strip()
                printer(f"{Color.YELLOW}!! mkvmerge completed with warnings: {detail}{Color.END}")
            _replace_with_retries(
                temp_out,
                path,
                retries=replace_retries,
                retry_delay=replace_retry_delay,
                sleeper=sleeper,
            )
            temp_out = None
        else:
            detail = (result.stderr or result.stdout or f"exit code {result.returncode}").strip()
            printer(f"{Color.RED}!! Muxing Error: {detail}{Color.END}")
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        printer(f"{Color.RED}!! Muxing Error: {detail}{Color.END}")
    except OSError as exc:
        printer(f"{Color.RED}!! Muxing Error: {exc}{Color.END}")
    finally:
        for temp_path in (xml_path, temp_out):
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning("Could not remove temp file %s: %s", temp_path, exc)
    return path


def _next_available_path(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}{suffix}"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate


def _rename_no_overwrite(src: Path, directory: Path, stem: str, suffix: str) -> Path:
    """Rename ``src`` into ``directory`` using ``_2``, ``_3`` suffixes without clobbering."""
    counter = 1
    while True:
        candidate = directory / (f"{stem}{suffix}" if counter == 1 else f"{stem}_{counter}{suffix}")
        if candidate == src:
            return src
        if os.name == "nt":
            if candidate.exists():
                counter += 1
                continue
            try:
                src.rename(candidate)
                return candidate
            except FileExistsError:
                counter += 1
                continue
        else:
            try:
                os.link(src, candidate)
            except FileExistsError:
                counter += 1
                continue
            except OSError as exc:
                if exc.errno not in _HARDLINK_UNSUPPORTED_ERRNOS:
                    raise
                # Filesystems without hard-link support fall back to checked rename.
                candidate = _next_available_path(directory, stem, suffix)
                if candidate == src:
                    return src
                src.rename(candidate)
                return candidate
            try:
                src.unlink()
            except OSError:
                candidate.unlink(missing_ok=True)
                raise
            return candidate


def safe_rename(
    old_path: str | Path,
    new_name: str,
    retries: int = 5,
    retry_delay: float = 1.0,
    sleeper: Callable[[float], None] = time.sleep,
) -> Path | None:
    """Rename ``old_path`` to ``new_name`` in the same folder without overwriting existing files."""
    src = Path(old_path)
    src_suffix = src.suffix
    if src_suffix and new_name.lower().endswith(src_suffix.lower()):
        stem = new_name[: -len(src_suffix)]
        suffix = new_name[-len(src_suffix) :]
    else:
        stem = new_name
        suffix = ""
    attempts = max(1, retries)

    for attempt in range(attempts):
        try:
            return _rename_no_overwrite(src, src.parent, stem, suffix)
        except OSError:
            if attempt < attempts - 1 and retry_delay > 0:
                sleeper(retry_delay)
    return None


# --- 7. Log Discovery & Tailing ---
def find_latest_combat_log(log_dir: str | Path) -> Path | None:
    """Return the newest regular ``WoWCombatLog.txt`` or ``WoWCombatLog-*.txt`` file."""
    directory = Path(log_dir)
    try:
        if not directory.is_dir():
            return None
        candidates: list[tuple[tuple[int, str], Path]] = []
        for entry in directory.iterdir():
            if not _COMBAT_LOG_FILE_RE.fullmatch(entry.name):
                continue
            try:
                file_stat = entry.stat()
            except OSError:
                continue
            if stat_mod.S_ISREG(file_stat.st_mode):
                candidates.append(((file_stat.st_mtime_ns, entry.name), entry))
    except OSError:
        return None
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def peek_combat_log_header(log_path: str | Path, max_lines: int = 10) -> CombatLogHeader | None:
    """Non-destructively inspect the start of a combat log for a ``COMBAT_LOG_VERSION`` header."""
    try:
        with Path(log_path).open("r", encoding="utf-8-sig", errors="replace") as handle:
            for _ in range(max_lines):
                line = handle.readline()
                if not line:
                    break
                event = parse_log_line(line)
                if isinstance(event, CombatLogHeader):
                    return event
    except OSError:
        return None
    return None


class LogTailer:
    """Tail the newest WoW combat log with rotation, truncation, and inode-replacement handling."""

    def __init__(self, log_dir: str | Path) -> None:
        self.log_dir = Path(log_dir)
        self.current_path: Path | None = None
        self.current_stat: os.stat_result | None = None
        self._file: BinaryIO | None = None
        self._file_id: tuple[int, int] | None = None
        self._offset: int = 0
        self._bom_pending: bool = False

    def __enter__(self) -> LogTailer:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the currently open log file handle if any."""
        if self._file is not None:
            with contextlib.suppress(OSError):
                self._file.close()
            self._file = None
        self._file_id = None
        self._offset = 0
        self._bom_pending = False

    def open_file(self, path: str | Path, *, start_at_end: bool = True) -> bool:
        """Open ``path`` in binary mode for exact byte-offset tracking with UTF-8 BOM handling."""
        target = Path(path)
        try:
            handle = target.open("rb")
        except OSError:
            return False
        try:
            file_stat = os.fstat(handle.fileno())
        except OSError:
            with contextlib.suppress(OSError):
                handle.close()
            return False

        self.close()
        self._file = handle
        self.current_path = target
        self.current_stat = file_stat
        self._file_id = (file_stat.st_dev, file_stat.st_ino)
        if start_at_end:
            self._offset = handle.seek(0, os.SEEK_END)
        else:
            self._offset = handle.seek(0, os.SEEK_SET)
        self._bom_pending = self._offset == 0
        return True

    def check_rotation(self) -> bool:
        """Check for newer log files, inode replacement, or in-place truncation.

        Returns ``True`` if the tailer switched to a new file, reopened a replaced file,
        or rewound after truncation.
        """
        latest = find_latest_combat_log(self.log_dir)
        if latest is not None and (self.current_path is None or latest != self.current_path):
            return self.open_file(latest, start_at_end=False)

        if self.current_path is None or self._file is None:
            return False

        try:
            disk_stat = self.current_path.stat()
        except FileNotFoundError:
            self.close()
            self.current_path = None
            self.current_stat = None
            return False
        except OSError:
            return False

        self.current_stat = disk_stat
        if (disk_stat.st_dev, disk_stat.st_ino) != self._file_id:
            return self.open_file(self.current_path, start_at_end=False)

        if disk_stat.st_size < self._offset:
            self._offset = self._file.seek(0, os.SEEK_SET)
            self._bom_pending = True
            return True

        return False

    def readline(self) -> str | None:
        """Read the next complete newline-terminated line, or ``None`` if unavailable."""
        if self._file is None:
            return None
        pos = self._file.tell()
        try:
            raw = self._file.readline()
        except OSError:
            return None
        if not raw:
            return None
        if not raw.endswith(b"\n"):
            # Wait until WoW finishes writing the line to avoid splitting UTF-8 or fields.
            self._file.seek(pos, os.SEEK_SET)
            return None
        self._offset = self._file.tell()
        was_bom_pending = self._bom_pending
        self._bom_pending = False
        if was_bom_pending and raw.startswith(codecs.BOM_UTF8):
            return raw.decode("utf-8-sig", errors="replace")
        return raw.decode("utf-8", errors="replace")


# --- 8. OBS Studio Launch & WebSocket Controller ---
def _is_obs_running(obs_exe_path: str) -> bool:
    if os.name == "nt":
        exe_name = Path(obs_exe_path).name or "obs64.exe"
        output = subprocess.check_output(
            ["tasklist", "/FI", f"IMAGENAME eq {exe_name}"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return exe_name.lower() in output.lower()
    if os.name == "posix":
        result = subprocess.run(
            ["pgrep", "-xi", "obs"],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode == 0
    return False


def launch_obs(
    obs_exe_path: str,
    *,
    sleeper: Callable[[float], None] = time.sleep,
    printer: Callable[[str], None] = print,
    wait_seconds: float = 10.0,
) -> bool:
    """Launch OBS Studio if it is not already running and ``obs_exe_path`` is valid."""
    normalized = obs_exe_path.strip()
    if not normalized or "path\\to" in normalized.lower() or "path/to" in normalized.lower():
        printer(
            f"{Color.YELLOW}>> OBS executable path not configured; skipping auto-launch.{Color.END}"
        )
        return False

    try:
        if _is_obs_running(normalized):
            printer(f"{Color.CYAN}>> OBS is already running.{Color.END}")
            return True
    except (OSError, subprocess.SubprocessError) as exc:
        printer(f"{Color.YELLOW}!! Warning during OBS process check: {exc}{Color.END}")

    obs_path = Path(normalized)
    if not obs_path.is_file():
        printer(
            f"{Color.YELLOW}>> OBS executable not found at {normalized}; "
            f"skipping auto-launch.{Color.END}"
        )
        return False

    try:
        printer(f"{Color.YELLOW}>> Launching OBS Studio...{Color.END}")
        popen_kwargs: dict[str, Any] = {"cwd": str(obs_path.parent)}
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        subprocess.Popen([str(obs_path)], **popen_kwargs)
        printer(f">> Waiting {wait_seconds:g} seconds for OBS to initialize...")
        sleeper(wait_seconds)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        printer(f"{Color.RED}!! Warning during OBS launch: {exc}{Color.END}")
        return False


def _safe_disconnect_client(client: Any) -> None:
    if client is None:
        return
    with contextlib.suppress(AttributeError, OSError, RuntimeError, WebSocketException):
        client.disconnect()


class ObsController:
    """Thread-safe wrapper around ``obs-websocket-py`` v1.0 with status checks and reconnect."""

    def __init__(
        self,
        host: str = OBS_HOST,
        port: int = OBS_PORT,
        password: str = OBS_PASSWORD,
        *,
        timeout: float = 10.0,
        reconnect_attempts: int = 2,
        reconnect_delay: float = 0.5,
        client_factory: Callable[..., Any] = obsws,
        sleeper: Callable[[float], None] = time.sleep,
        printer: Callable[[str], None] = print,
    ) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.timeout = timeout
        self.reconnect_attempts = reconnect_attempts
        self.reconnect_delay = reconnect_delay
        self._client_factory = client_factory
        self._sleeper = sleeper
        self._printer = printer
        self._obs_lock = threading.Lock()
        self._client: Any | None = None

    @property
    def is_connected(self) -> bool:
        """Return whether an OBS WebSocket client is currently connected."""
        with self._obs_lock:
            return self._client is not None

    def _connect_once_locked(self) -> bool:
        client: Any | None = None
        try:
            client = self._client_factory(
                self.host,
                self.port,
                self.password,
                timeout=self.timeout,
            )
            client.connect()
            if getattr(client, "legacy", False):
                self._printer(
                    f"{Color.YELLOW}!! Warning: OBS WebSocket v4 (port 4444) detected. "
                    f"OBS 28+ WebSocket v5 (default port 4455) is required for "
                    f"StartRecord/StopRecord.{Color.END}"
                )
            self._client = client
            return True
        except _OBS_EXCEPTIONS as exc:
            _safe_disconnect_client(client)
            logger.debug("OBS connect error: %s", exc)
            return False

    def connect(self, max_attempts: int = 3, retry_delay: float = 5.0) -> bool:
        """Connect to OBS WebSocket with bounded retries."""
        with self._obs_lock:
            if self._client is not None:
                return True
            attempts = max(1, max_attempts)
            for attempt in range(1, attempts + 1):
                if self._connect_once_locked():
                    self._printer(f"{Color.GREEN}>> OBS CONNECTED successfully.{Color.END}")
                    return True
                self._printer(
                    f"{Color.YELLOW}!! Connection attempt {attempt}/{attempts} failed...{Color.END}"
                )
                if attempt < attempts and retry_delay > 0:
                    self._sleeper(retry_delay)
            return False

    def disconnect(self, lock_timeout: float | None = None) -> None:
        """Safely disconnect the active OBS WebSocket client."""
        acquired = (
            self._obs_lock.acquire()
            if lock_timeout is None
            else self._obs_lock.acquire(timeout=max(0.0, lock_timeout))
        )
        if not acquired:
            logger.warning("Timed out waiting for OBS lock during disconnect.")
            return
        try:
            client = self._client
            self._client = None
        finally:
            self._obs_lock.release()
        _safe_disconnect_client(client)

    def _call_with_reconnect(self, request: Any) -> Any | None:
        with self._obs_lock:
            if self._client is None and not self._reconnect_locked():
                return None

            try:
                return self._client.call(request)
            except MessageTimeout as exc:
                self._printer(
                    f"{Color.RED}!! OBS request timed out ({exc}); "
                    f"not retrying to avoid recording state desync.{Color.END}"
                )
                return None
            except _OBS_RECONNECT_EXCEPTIONS as exc:
                self._printer(
                    f"{Color.YELLOW}!! OBS call failed ({exc}); reconnecting...{Color.END}"
                )
                stale = self._client
                self._client = None
                _safe_disconnect_client(stale)

            if not self._reconnect_locked():
                return None

            try:
                return self._client.call(request)
            except MessageTimeout as exc:
                self._printer(
                    f"{Color.RED}!! OBS request timed out after reconnect ({exc}); "
                    f"not retrying to avoid recording state desync.{Color.END}"
                )
                return None
            except _OBS_RECONNECT_EXCEPTIONS as exc:
                self._printer(f"{Color.RED}!! OBS Error after reconnect: {exc}{Color.END}")
                stale = self._client
                self._client = None
                _safe_disconnect_client(stale)
                return None

    def _reconnect_locked(self) -> bool:
        attempts = max(1, self.reconnect_attempts)
        for attempt in range(1, attempts + 1):
            if self._connect_once_locked():
                self._printer(f"{Color.GREEN}>> OBS RECONNECTED successfully.{Color.END}")
                return True
            if attempt < attempts and self.reconnect_delay > 0:
                self._sleeper(self.reconnect_delay * (2 ** (attempt - 1)))
        return False

    def start_recording(self, event_name: str = "") -> bool:
        """Request OBS to start recording and verify ``response.status`` is truthy."""
        response = self._call_with_reconnect(requests.StartRecord())
        if response is None or not bool(getattr(response, "status", False)):
            self._printer(
                f"{Color.RED}!! OBS StartRecord failed or was rejected for: "
                f"{event_name or DEFAULT_UNKNOWN_EVENT}{Color.END}"
            )
            return False
        label = event_name or DEFAULT_UNKNOWN_EVENT
        self._printer(f"{Color.CYAN}{Color.BOLD}!!! RECORDING STARTED: {label}{Color.END}")
        return True

    def stop_recording(self) -> str | None:
        """Request OBS to stop recording and return ``outputPath`` when confirmed."""
        response = self._call_with_reconnect(requests.StopRecord())
        if response is None or not bool(getattr(response, "status", False)):
            self._printer(f"{Color.RED}!! OBS StopRecord failed or was rejected.{Color.END}")
            return None
        self._printer(f"{Color.CYAN}!!! RECORDING STOPPED{Color.END}")
        datain = getattr(response, "datain", None)
        if not isinstance(datain, dict):
            return None
        output_path = datain.get("outputPath")
        return output_path if isinstance(output_path, str) and output_path else None


# --- 9. State Machine Engine ---
class AutoClipEngine:
    """Thread-safe encounter and Mythic+ state machine driving OBS recording and chapters."""

    def __init__(
        self,
        obs: ObsBackend,
        config: AppConfig | None = None,
        *,
        log_path: str | Path | None = None,
        mkvmerge_cmd: str | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        sleeper: Callable[[float], None] = time.sleep,
        muxer: Callable[[str | Path, Sequence[tuple[float, str]], str | None], Path] = mux_chapters,
        renamer: Callable[..., Path | None] = safe_rename,
        sync_finalize: bool = False,
        printer: Callable[[str], None] = print,
    ) -> None:
        """Initialize the engine.

        ``renamer`` is invoked as ``renamer(final_path, new_name, retries=..., retry_delay=...,
        sleeper=...)`` matching :func:`safe_rename`.
        """
        self._obs = obs
        self._config = config or AppConfig()
        self._log_path: Path | None = Path(log_path) if log_path is not None else None
        self._mkvmerge_cmd = mkvmerge_cmd
        self._clock = clock
        self._sleeper = sleeper
        self._muxer = muxer
        self._renamer = renamer
        self._sync_finalize = sync_finalize
        self._printer = printer

        self._state_lock = threading.Lock()
        self.is_recording: bool = False
        self.is_finalizing: bool = False
        self.is_mplus_active: bool = False
        self.log_start_time: datetime | None = None
        self.current_enc_id: str | None = None
        self.encounter_instance_id: str | None = None
        self.current_event_name: str = DEFAULT_UNKNOWN_EVENT
        self.active_markers: list[tuple[float, str]] = []
        self.active_mplus_bosses: dict[str, str] = {}
        self.latest_header: CombatLogHeader | None = None

        self._starting: bool = False
        self._accepting_markers: bool = False
        self._last_header_key: tuple[int | None, str | None, str | None, int | None] | None = None
        self._warned_advanced_log_disabled: bool = False
        self._finalizer_thread: threading.Thread | None = None

    def set_log_path(self, log_path: str | Path) -> None:
        """Update the active combat log path used for edition detection."""
        with self._state_lock:
            self._log_path = Path(log_path)

    def seed_header(self, header: CombatLogHeader) -> None:
        """Seed initial header metadata already reported at startup to avoid duplicate logs."""
        with self._state_lock:
            self.latest_header = header
            self._last_header_key = (
                header.version,
                header.advanced_log_enabled,
                header.build_version,
                header.project_id,
            )
            warn_disabled = (
                header.advanced_log_enabled == "0" and not self._warned_advanced_log_disabled
            )
            if warn_disabled:
                self._warned_advanced_log_disabled = True
        if warn_disabled:
            self._printer(
                f"{Color.YELLOW}!! Warning: Advanced Combat Logging is disabled "
                f"(ADVANCED_LOG_ENABLED=0). Enable it in WoW Network settings for complete "
                f"log metadata.{Color.END}"
            )

    def handle_line(self, line: str, *, reference_time: datetime | None = None) -> None:
        """Parse and process a single combat log line."""
        event = parse_log_line(line, reference_time=reference_time)
        if event is not None:
            self.handle_event(event)

    def handle_event(self, event: LogEvent) -> None:
        """Process a parsed combat log event."""
        if isinstance(event, CombatLogHeader):
            self._handle_header(event)
        elif isinstance(event, ChallengeModeStartEvent):
            self._handle_mplus_start(event)
        elif isinstance(event, ChallengeModeEndEvent):
            self._handle_mplus_end(event)
        elif isinstance(event, EncounterStartEvent):
            self._handle_encounter_start(event)
        elif isinstance(event, EncounterEndEvent):
            self._handle_encounter_end(event)
        elif isinstance(event, ZoneChangeEvent):
            self._handle_zone_change(event)
        elif isinstance(event, PlayerDeathEvent):
            self._handle_player_death(event)

    def wait_for_finalizer(self, timeout: float | None = None) -> None:
        """Wait for any in-flight finalizer thread to complete."""
        with self._state_lock:
            thread = self._finalizer_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    def _handle_header(self, event: CombatLogHeader) -> None:
        key = (event.version, event.advanced_log_enabled, event.build_version, event.project_id)
        messages: list[str] = []
        with self._state_lock:
            self.latest_header = event
            changed = key != self._last_header_key
            if changed:
                self._last_header_key = key
                edition = detect_wow_edition(self._log_path or "", event)
                details = [f"v{event.version}" if event.version is not None else "v?"]
                if event.build_version:
                    details.append(f"Build {event.build_version}")
                if event.project_id is not None:
                    details.append(f"Project {event.project_id}")
                messages.append(
                    f"{Color.CYAN}>> Combat Log Header: {edition} "
                    f"({' | '.join(details)}){Color.END}"
                )
            if event.advanced_log_enabled == "0" and not self._warned_advanced_log_disabled:
                self._warned_advanced_log_disabled = True
                messages.append(
                    f"{Color.YELLOW}!! Warning: Advanced Combat Logging is disabled "
                    f"(ADVANCED_LOG_ENABLED=0). Enable it in WoW Network settings for complete "
                    f"log metadata.{Color.END}"
                )
        for msg in messages:
            self._printer(msg)

    def _try_begin_start(self) -> bool:
        with self._state_lock:
            if self.is_recording or self.is_finalizing or self._starting:
                return False
            self._starting = True
            return True

    def _finish_start(
        self,
        *,
        started: bool,
        sanitized_name: str,
        timestamp: datetime | None,
        is_mplus: bool,
        enc_id: str | None,
        instance_id: str | None,
    ) -> None:
        with self._state_lock:
            self._starting = False
            if not started:
                return
            self.is_recording = True
            self.is_mplus_active = is_mplus
            self.log_start_time = timestamp
            self.current_enc_id = enc_id
            self.encounter_instance_id = instance_id
            self.current_event_name = sanitized_name
            self.active_markers = []
            self.active_mplus_bosses = {}
            self._accepting_markers = True

    def _handle_mplus_start(self, event: ChallengeModeStartEvent) -> None:
        if not self._try_begin_start():
            return
        display_name = f"M+ {event.zone_name} (+{event.key_level})"
        sanitized_name = sanitize_filename(f"MPlus_{event.zone_name}_plus{event.key_level}")
        started = False
        try:
            started = self._obs.start_recording(display_name)
        finally:
            self._finish_start(
                started=started,
                sanitized_name=sanitized_name,
                timestamp=event.timestamp,
                is_mplus=True,
                enc_id=None,
                instance_id=event.instance_id,
            )

    def _handle_mplus_end(self, event: ChallengeModeEndEvent) -> None:
        with self._state_lock:
            if not self.is_recording or not self.is_mplus_active or self.is_finalizing:
                return
            event_name = self.current_event_name
            result_label = "KILL" if event.result == "1" else "WIPE"
            stop_delay = self._config.stop_delay_seconds
            self.is_finalizing = True
            self.is_mplus_active = False
            self.current_enc_id = None
            self.encounter_instance_id = None
            self.active_mplus_bosses = {}
        self._schedule_finalizer(event_name, result_label, stop_delay)

    def _handle_encounter_start(self, event: EncounterStartEvent) -> None:
        orphan_event_name: str | None = None
        nested_offset: float | None = None

        with self._state_lock:
            if self.is_finalizing or self._starting:
                return
            if self.is_recording and self.is_mplus_active:
                self.active_mplus_bosses[event.enc_id] = event.boss_name
                nested_offset = compute_log_offset(self.log_start_time, event.timestamp)
                self.active_markers.append((nested_offset, f"Boss Start: {event.boss_name}"))
            elif self.is_recording and not self.is_mplus_active:
                orphan_event_name = self.current_event_name
                self.is_finalizing = True
                self.current_enc_id = None
                self.encounter_instance_id = None
            else:
                self._starting = True

        if nested_offset is not None:
            self._printer(
                f"{Color.CYAN}>> BOSS START: {event.boss_name} "
                f"(Log Sync: {nested_offset:.1f}s){Color.END}"
            )
            return

        if orphan_event_name is not None:
            self._printer(
                f"{Color.YELLOW}!! Orphaned encounter detected; finalizing previous clip as "
                f"INCOMPLETE before starting: {event.boss_name}{Color.END}"
            )
            self._run_finalizer(orphan_event_name, "INCOMPLETE", stop_delay=0.0)
            if not self._try_begin_start():
                return

        sanitized_name = sanitize_filename(event.boss_name)
        started = False
        try:
            started = self._obs.start_recording(event.boss_name)
        finally:
            self._finish_start(
                started=started,
                sanitized_name=sanitized_name,
                timestamp=event.timestamp,
                is_mplus=False,
                enc_id=event.enc_id,
                instance_id=event.instance_id,
            )

    def _handle_encounter_end(self, event: EncounterEndEvent) -> None:
        nested_message: str | None = None
        stop_context: tuple[str, str, float] | None = None

        with self._state_lock:
            if not self.is_recording or self.is_finalizing:
                return
            if self.is_mplus_active:
                boss_name = self.active_mplus_bosses.pop(event.enc_id, event.boss_name)
                label_word = "Defeated" if event.result == "1" else "Wipe"
                offset = compute_log_offset(self.log_start_time, event.timestamp)
                self.active_markers.append((offset, f"Boss {label_word}: {boss_name}"))
                nested_message = (
                    f"{Color.CYAN}>> BOSS {label_word.upper()}: {boss_name} "
                    f"(Log Sync: {offset:.1f}s){Color.END}"
                )
            elif event.enc_id == self.current_enc_id:
                result_label = "KILL" if event.result == "1" else "WIPE"
                stop_context = (
                    self.current_event_name,
                    result_label,
                    self._config.stop_delay_seconds,
                )
                self.is_finalizing = True
                self.current_enc_id = None
                self.encounter_instance_id = None

        if nested_message is not None:
            self._printer(nested_message)
            return
        if stop_context is not None:
            self._schedule_finalizer(*stop_context)

    def _handle_zone_change(self, event: ZoneChangeEvent) -> None:
        orphan_context: tuple[str, str, str] | None = None
        with self._state_lock:
            if not self.is_recording or self.is_mplus_active or self.is_finalizing:
                return
            zone_clean = event.zone_name.strip()
            if not zone_clean or zone_clean.upper() == "UNKNOWN AREA":
                return
            if not self.encounter_instance_id or not event.instance_id:
                return
            if event.instance_id == self.encounter_instance_id:
                return
            orphan_context = (
                self.current_event_name,
                self.encounter_instance_id,
                event.instance_id,
            )
            self.is_finalizing = True
            self.current_enc_id = None
            self.encounter_instance_id = None

        if orphan_context is not None:
            event_name, prev_inst, new_inst = orphan_context
            self._printer(
                f"{Color.YELLOW}!! Instance changed ({prev_inst} -> {new_inst}, "
                f"{event.zone_name}); finalizing orphaned encounter as INCOMPLETE.{Color.END}"
            )
            self._run_finalizer(event_name, "INCOMPLETE", stop_delay=0.0)

    def _handle_player_death(self, event: PlayerDeathEvent) -> None:
        message: str | None = None
        with self._state_lock:
            if not (self.is_recording and self._accepting_markers):
                return
            if event.timestamp is None or self.log_start_time is None:
                return
            offset = compute_log_offset(self.log_start_time, event.timestamp)
            self.active_markers.append((offset, f"Died: {event.dest_name}"))
            message = (
                f"{Color.RED}>> PLAYER DEATH: {event.dest_name} "
                f"(Log Sync: {offset:.1f}s){Color.END}"
            )
        if message is not None:
            self._printer(message)

    def _schedule_finalizer(self, event_name: str, result_label: str, stop_delay: float) -> None:
        if self._sync_finalize:
            self._run_finalizer(event_name, result_label, stop_delay)
            return
        thread = threading.Thread(
            target=self._run_finalizer,
            args=(event_name, result_label, stop_delay),
            name="WoWOBSAutoClip-Finalizer",
            daemon=True,
        )
        with self._state_lock:
            self._finalizer_thread = thread
        thread.start()

    def _run_finalizer(self, event_name: str, result_label: str, stop_delay: float) -> None:
        if stop_delay > 0:
            self._printer(f">> Waiting {stop_delay:g}s to finalize log data...")
            self._sleeper(stop_delay)

        with self._state_lock:
            # Snapshot markers after stop_delay so post-ENCOUNTER_END wipe deaths are included.
            markers = list(self.active_markers)
            self.active_markers = []
            self._accepting_markers = False
            self.is_recording = False
            self.is_mplus_active = False
            self.log_start_time = None
            self.current_enc_id = None
            self.encounter_instance_id = None
            self.active_mplus_bosses = {}

        try:
            output_path = self._obs.stop_recording()
            if not output_path:
                self._printer(
                    f"{Color.YELLOW}!! Warning: OBS returned no output file for "
                    f"{event_name} ({result_label}); skipping chapter muxing and "
                    f"rename.{Color.END}"
                )
                return
            if self._config.post_stop_flush_seconds > 0:
                self._sleeper(self._config.post_stop_flush_seconds)

            final_path = Path(self._muxer(output_path, markers, self._mkvmerge_cmd))
            timestamp = self._clock().strftime("%Y-%m-%d_%H-%M-%S")
            new_name = f"{timestamp}_{event_name}_{result_label}{final_path.suffix}"
            renamed = self._renamer(
                final_path,
                new_name,
                retries=self._config.rename_retries,
                retry_delay=self._config.rename_retry_delay_seconds,
                sleeper=self._sleeper,
            )
            if renamed:
                color = Color.GREEN if result_label == "KILL" else Color.YELLOW
                display_name = renamed.name if isinstance(renamed, Path) else new_name
                self._printer(f"{color}{Color.BOLD}>> FINALIZED: {display_name}{Color.END}\n")
            else:
                self._printer(
                    f"{Color.RED}!! Error: Could not rename {final_path.name} "
                    f"(File Locked){Color.END}"
                )
        finally:
            with self._state_lock:
                self.is_finalizing = False


# --- 10. Monitor Loop & Entrypoint ---
def _wait_for_combat_log(
    config: AppConfig,
    *,
    sleeper: Callable[[float], None] = time.sleep,
    printer: Callable[[str], None] = print,
) -> tuple[Path, bool]:
    """Return ``(log_path, start_at_end)``, waiting if the directory or log is not yet present."""
    existing = find_latest_combat_log(config.wow_log_directory)
    if existing is not None:
        return existing, True

    printer(f"{Color.YELLOW}>> Waiting for combat log in {config.wow_log_directory}...{Color.END}")
    while True:
        sleeper(config.directory_wait_interval_seconds)
        found = find_latest_combat_log(config.wow_log_directory)
        if found is not None:
            return found, False


def _print_log_info(
    tailer: LogTailer,
    engine: AutoClipEngine,
    config: AppConfig,
    *,
    printer: Callable[[str], None] = print,
) -> datetime | None:
    if tailer.current_path is None:
        return None
    header = peek_combat_log_header(tailer.current_path)
    edition = detect_wow_edition(tailer.current_path, header)
    engine.set_log_path(tailer.current_path)
    if header is not None:
        engine.seed_header(header)

    printer(f"{Color.CYAN}>> FULL LOG PATH: {tailer.current_path}{Color.END}")
    if header is not None:
        details = [f"v{header.version}" if header.version is not None else "v?"]
        if header.build_version:
            details.append(f"Build {header.build_version}")
        if header.project_id is not None:
            details.append(f"Project {header.project_id}")
        printer(f"{Color.CYAN}>> {edition} ({' | '.join(details)}){Color.END}")
    else:
        printer(f"{Color.CYAN}>> {edition}{Color.END}")

    if tailer.current_stat is None:
        return None
    age_minutes = (time.time() - tailer.current_stat.st_mtime) / 60
    if age_minutes > config.freshness_warning_minutes:
        printer(
            f"{Color.YELLOW}!! NOTE: This log is {age_minutes:.0f} mins old. "
            f"Waiting for data...{Color.END}"
        )
    return datetime.fromtimestamp(tailer.current_stat.st_mtime).astimezone()


def start_monitor(config: AppConfig | None = None) -> None:
    """Start monitoring World of Warcraft combat logs and driving OBS Studio."""
    cfg = config or AppConfig(
        obs_host=OBS_HOST,
        obs_port=OBS_PORT,
        obs_password=OBS_PASSWORD,
        wow_log_directory=WOW_LOG_DIRECTORY,
        stop_delay_seconds=STOP_DELAY_SECONDS,
        mkvmerge_cmd=MKVMERGE_CMD,
        obs_exe_path=OBS_EXE_PATH,
    )

    enable_ansi_colors()
    print(f"{Color.GREEN}{Color.BOLD}[SUCCESS] Monitoring WoW Logs...{Color.END}")
    print("(Keep this window open while playing!)")
    print(f"{Color.CYAN}>> VERSION: {APP_VERSION}{Color.END}\n")

    try:
        launch_obs(cfg.obs_exe_path)

        mkvmerge_cmd = resolve_mkvmerge_cmd(cfg.mkvmerge_cmd)
        if mkvmerge_cmd is None:
            print(
                f"{Color.YELLOW}>> MKVToolNix (mkvmerge) not found; chapter muxing disabled "
                f"(recording and renaming remain active).{Color.END}"
            )

        wow_log_path, start_at_end = _wait_for_combat_log(cfg)
    except KeyboardInterrupt:
        print(f"\n{Color.YELLOW}>> Stopped by user.{Color.END}")
        return

    obs = ObsController(
        host=cfg.obs_host,
        port=cfg.obs_port,
        password=cfg.obs_password,
        timeout=cfg.obs_timeout_seconds,
    )
    engine = AutoClipEngine(obs=obs, config=cfg, log_path=wow_log_path, mkvmerge_cmd=mkvmerge_cmd)

    with LogTailer(cfg.wow_log_directory) as tailer:
        if not tailer.open_file(wow_log_path, start_at_end=start_at_end):
            print(f"{Color.RED}!! Could not open combat log: {wow_log_path}{Color.END}")
            return
        log_ref_time = _print_log_info(tailer, engine, cfg)

        try:
            if not obs.connect():
                return
        except KeyboardInterrupt:
            print(f"\n{Color.YELLOW}>> Stopped by user.{Color.END}")
            return

        print(f"{Color.GREEN}{Color.BOLD}>> MONITORING ACTIVE <<{Color.END}")
        last_rotation_check = time.monotonic()
        try:
            while True:
                line = tailer.readline()
                if line is not None:
                    engine.handle_line(line, reference_time=log_ref_time)
                    continue

                now_mono = time.monotonic()
                if now_mono - last_rotation_check >= cfg.rotation_check_interval_seconds:
                    last_rotation_check = now_mono
                    prev_path = tailer.current_path
                    if tailer.check_rotation():
                        if tailer.current_stat is not None:
                            log_ref_time = datetime.fromtimestamp(
                                tailer.current_stat.st_mtime
                            ).astimezone()
                        if tailer.current_path is not None and tailer.current_path != prev_path:
                            print(
                                f"{Color.CYAN}>> Switched to new log: "
                                f"{tailer.current_path}{Color.END}"
                            )
                            _print_log_info(tailer, engine, cfg)
                time.sleep(cfg.poll_interval_seconds)
        except KeyboardInterrupt:
            print(f"\n{Color.YELLOW}>> Stopped by user.{Color.END}")
        finally:
            engine.wait_for_finalizer(timeout=max(15.0, cfg.stop_delay_seconds + 10.0))
            obs.disconnect(lock_timeout=2.0)


def main() -> None:
    """CLI entrypoint."""
    start_monitor()


if __name__ == "__main__":
    main()
