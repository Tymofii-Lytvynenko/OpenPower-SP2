"""Build profile-local BYOD audio catalog (SFX from sp2.glm + adaptive music from data/adaptivemusic).

Verified against SDK 1.5.7 Client/Source/sp2_sound.cpp & MODS/SP2/data/adaptivemusic/AdaptiveMusics.xml.
All audio assets remain strictly local to the user's BYOD profile cache and are never committed to Git.
"""

from __future__ import annotations

import hashlib
import json
import struct
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory

from sp2_importer.discovery import SP2Installation, discover_sp2_installation
from sp2_importer.inventory import fingerprint_file

AUDIO_MANIFEST_SCHEMA_VERSION = 1

# Verified SDK 1.5.7 Client/Source/sp2_sound.cpp CreateSoundTable() mapping.
SOUND_EVENT_FILES: dict[str, tuple[str, str]] = {
    "invalid_action": ("./data/sounds/interface/", "invalid_action_a.wav"),
    "advisor_warning": ("./data/sounds/interface/", "advisor_warning_a.wav"),
    "confirm_order": ("./data/sounds/interface/", "confirm_order_a.wav"),
    "incoming_chat": ("./data/sounds/interface/", "incoming_chat_a.wav"),
    "military_move": ("./data/sounds/interface/", "military_move_a.wav"),
    "military_order": ("./data/sounds/interface/", "military_order_a.wav"),
    "military_status_change": (
        "./data/sounds/interface/",
        "military_status_change_a.wav",
    ),
    "incoming_mail": ("./data/sounds/interface/", "incomig_mail_a.wav"),
    "zoom_to_country": ("./data/sounds/interface/", "move_globe_medium_a.wav"),
    "mouse_click": ("./data/sounds/interface/", "mouse_click_a.wav"),
    "combat_won": ("./data/sounds/combat/", "combat_won_a.wav"),
    "combat_lost": ("./data/sounds/combat/", "combat_lost_a.wav"),
    "order_attack": ("./data/sounds/combat/", "order_attack1.wav"),
    "order_defend": ("./data/sounds/combat/", "order_defend1.wav"),
    "nuclear_launch": ("./data/sounds/strategic/", "nuclear_launch_a.wav"),
    "nuclear_strike": ("./data/sounds/strategic/", "nuclear_strike_a.wav"),
    "nuclear_warning": ("./data/sounds/strategic/", "nuclear_launch_warning_a.wav"),
    "amds_launch": ("./data/sounds/strategic/", "launch_interception_a.wav"),
    "amds_fail": ("./data/sounds/strategic/", "failed_interception_a.wav"),
    "amds_success": ("./data/sounds/strategic/", "succesful_interception_a.wav"),
}

_SOUND_DIR_PREFIX = "./data/sounds/"


def _read_glm_wav_entries(glm_path: Path) -> list[tuple[str, str, int, int]]:
    """Index all uncompressed .wav files under ./data/Sounds/ inside sp2.glm."""
    if not glm_path.is_file():
        return []
    found: list[tuple[str, str, int, int]] = []
    with glm_path.open("rb") as fh:
        raw_count = fh.read(4)
        if len(raw_count) < 4:
            return []
        num_dirs = struct.unpack("<I", raw_count)[0]
        for _ in range(num_dirs):
            raw_dlen = fh.read(4)
            if len(raw_dlen) < 4:
                break
            dlen = struct.unpack("<I", raw_dlen)[0]
            dname = (
                fh.read(dlen)
                .rstrip(b"\x00")
                .decode("latin1", errors="replace")
                .lower()
                .replace("\\", "/")
            )
            raw_nfiles = fh.read(4)
            if len(raw_nfiles) < 4:
                break
            nfiles = struct.unpack("<I", raw_nfiles)[0]
            for _ in range(nfiles):
                flen = struct.unpack("<I", fh.read(4))[0]
                fname = (
                    fh.read(flen)
                    .rstrip(b"\x00")
                    .decode("latin1", errors="replace")
                    .lower()
                )
                foff, fsize = struct.unpack("<QQ", fh.read(16))
                flag = fh.read(1)[0]
                if (
                    flag == 0
                    and dname.startswith(_SOUND_DIR_PREFIX)
                    and fname.endswith(".wav")
                ):
                    found.append((dname, fname, int(foff), int(fsize)))
    return found


def _case_insensitive_child(parent: Path, name: str) -> Path | None:
    if not parent.is_dir():
        return None
    direct = parent / name
    if direct.exists():
        return direct
    target = name.lower()
    for entry in parent.iterdir():
        if entry.name.lower() == target:
            return entry
    return None


class _AdaptiveMusicParser(HTMLParser):
    """Minimal XXE-free parser for SP2's 3-level AdaptiveMusics.xml hierarchy."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._stack: list[str] = []
        self._buf: list[str] = []
        self.themes: dict[str, dict[str, list[str]]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        self._stack.append(tag.strip())
        self._buf.clear()

    def handle_data(self, data: str) -> None:
        if len(self._stack) == 4:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        del tag
        if len(self._stack) == 4:
            leaf = self._stack[-1].lower()
            text = "".join(self._buf).strip()
            if leaf != "fadein" and text:
                mood = self._stack[1]
                theme = self._stack[2]
                self.themes.setdefault(mood, {}).setdefault(theme, []).append(text)
        if self._stack:
            self._stack.pop()
        self._buf.clear()


def _resolve_theme_tracks(theme_dir: Path, filenames: list[str]) -> list[str]:
    tracks: list[str] = []
    for name in filenames:
        wav = _case_insensitive_child(theme_dir, name)
        if wav is not None and wav.is_file():
            tracks.append(str(wav.resolve()))
    return tracks


def parse_adaptive_music_catalog(mod_dir: Path) -> dict[str, list[str]]:
    """Parse MODS/SP2/data/adaptivemusic/AdaptiveMusics.xml into mood -> track paths."""
    music_root = mod_dir / "data" / "adaptivemusic"
    xml_path = _case_insensitive_child(music_root, "AdaptiveMusics.xml")
    if xml_path is None or not xml_path.is_file():
        return {}
    parser = _AdaptiveMusicParser()
    parser.feed(xml_path.read_text(encoding="latin1", errors="replace"))
    parser.close()
    catalog: dict[str, list[str]] = {}
    for mood_name, themes in parser.themes.items():
        mood_dir = _case_insensitive_child(music_root, mood_name)
        if mood_dir is None:
            continue
        tracks: list[str] = []
        for theme_name, filenames in themes.items():
            theme_dir = _case_insensitive_child(mood_dir, theme_name)
            if theme_dir is None:
                continue
            tracks.extend(_resolve_theme_tracks(theme_dir, filenames))
        if tracks:
            catalog[mood_name.lower()] = tracks
    return catalog


def _extract_sfx_files(
    glm_path: Path, entries: list[tuple[str, str, int, int]], dest_root: Path
) -> dict[tuple[str, str], str]:
    extracted: dict[tuple[str, str], str] = {}
    if not entries or not glm_path.is_file():
        return extracted
    with glm_path.open("rb") as fh:
        for dname, fname, foff, fsize in entries:
            rel_dir = dname.removeprefix(_SOUND_DIR_PREFIX).strip("/")
            out_dir = dest_root / "sfx" / rel_dir
            out_dir.mkdir(parents=True, exist_ok=True)
            out_file = out_dir / fname
            fh.seek(foff)
            out_file.write_bytes(fh.read(fsize))
            extracted[(dname, fname)] = str(Path("sfx") / rel_dir / fname).replace(
                "\\", "/"
            )
    return extracted


def build_audio_assets(
    cache_root: Path, installation: SP2Installation | None = None
) -> Path:
    """Build or reuse a profile-local BYOD audio cache and manifest.json."""
    source = installation or discover_sp2_installation()
    glm_path = source.mod_dir / "sp2.glm"
    cache = cache_root / "audio"
    cache.mkdir(parents=True, exist_ok=True)

    moods = parse_adaptive_music_catalog(source.mod_dir)
    digest = hashlib.sha256(b"sp2-audio-v1")
    if glm_path.is_file():
        digest.update(fingerprint_file(glm_path, max_hash_bytes=1_048_576).encode())
    digest.update(json.dumps(moods, sort_keys=True).encode("utf-8"))

    target = cache / digest.hexdigest()
    manifest_path = target / "manifest.json"
    if manifest_path.is_file():
        return target

    entries = _read_glm_wav_entries(glm_path)
    with TemporaryDirectory(dir=cache) as tmp:
        stage = Path(tmp) / "audio"
        stage.mkdir()
        extracted = _extract_sfx_files(glm_path, entries, stage)
        sfx_map: dict[str, str] = {}
        for event_key, (dname, fname) in SOUND_EVENT_FILES.items():
            rel = extracted.get((dname.lower(), fname.lower()))
            if rel is not None:
                sfx_map[event_key] = rel
        payload = {
            "schema_version": AUDIO_MANIFEST_SCHEMA_VERSION,
            "sfx": sfx_map,
            "all_sfx_count": len(extracted),
            "moods": moods,
        }
        (stage / "manifest.json").write_text(
            json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
        )
        try:
            stage.rename(target)
        except FileExistsError:
            if not target.is_dir():
                raise
    return target
