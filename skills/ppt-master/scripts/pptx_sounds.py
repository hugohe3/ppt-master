#!/usr/bin/env python3
"""PPT Master - Sound cue validation for authored and packaged motion.

Usage:
    Call validate_sound_payload(payload, suffix) before embedding a sound.

Examples:
    validate_sound_payload(path.read_bytes(), path.suffix)

Dependencies:
    Standard library for PCM WAV, ffprobe for other audio streams.
"""

from __future__ import annotations

import io
import json
import struct
import subprocess
import tempfile
import wave
from pathlib import Path


def validate_sound_payload(payload: bytes, suffix: str) -> None:
    """Require complete PCM samples or at least one decodable compressed frame."""
    suffix = suffix.lower()
    if not payload:
        raise ValueError("empty sound file")
    if suffix == ".wav":
        if payload[:4] not in {b"RIFF", b"RF64"} or payload[8:12] != b"WAVE":
            raise ValueError("sound is not RIFF/RF64 WAVE")
        if payload[:4] == b"RIFF":
            try:
                with wave.open(io.BytesIO(payload), "rb") as stream:
                    count = stream.getnframes()
                    size = count * stream.getnchannels() * stream.getsampwidth()
                    if not count or not stream.getframerate() or len(stream.readframes(count)) != size:
                        raise ValueError("WAV has empty or truncated sample data")
                    return
            except (EOFError, RuntimeError, struct.error) as exc:
                raise ValueError("incomplete WAV format or sample data") from exc
            except wave.Error as exc:
                if not str(exc).startswith("unknown format"):
                    raise ValueError(f"invalid WAV format or sample data: {exc}") from exc

    # The standard wave reader does not support compressed streams or RF64.
    # A seekable file also handles M4A files with trailing sample tables.
    demuxer = {".wav": "wav", ".m4a": "mov", ".mp3": "mp3"}.get(suffix)
    if not demuxer:
        raise ValueError(f"unsupported sound format {suffix!r}")
    try:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / f"cue{suffix}"
            path.write_bytes(payload)
            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-f", demuxer,
                    "-select_streams", "a:0", "-count_frames", "-show_entries",
                    "stream=nb_read_frames", "-of", "json", str(path),
                ],
                capture_output=True, check=True,
            )
        streams = json.loads(probe.stdout).get("streams", [])
        if any(int(stream.get("nb_read_frames", 0)) > 0 for stream in streams):
            return
    except OSError as exc:
        raise ValueError(f"cannot probe {suffix} sound. Install ffprobe or use PCM WAV: {exc}") from exc
    except (subprocess.CalledProcessError, ValueError) as exc:
        raise ValueError(f"invalid {suffix} sound or no decodable audio frames") from exc
    raise ValueError(f"{suffix} sound has no decodable audio frames")
