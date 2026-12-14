"""Text prompt to WAV with a local ACE-Step 1.5 server (REST API: docs/en/API.md in ace-step/ACE-Step-1.5).

The user starts the server themselves (`uv run acestep-api`); this module only talks to it:
POST /release_task, poll POST /query_result, then GET the /v1/audio file into <directory>/<name>.wav.
Stdlib only. Config comes from the environment on each call:
ABLETON_MCP_ACESTEP_URL (default http://localhost:8001) and ACESTEP_API_KEY (optional Bearer token).
"""

import http.client
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .midifile import _SAFE_NAME
from .theory import parse_root

AUDIO_DIR = Path.home() / "Music" / "ableton-mcp" / "audio"
DEFAULT_URL = "http://localhost:8001"
REQUEST_TIMEOUT_S = 30  # one HTTP call; the whole generation is bounded by generate's timeout_s


class AceStepError(Exception):
    """ACE-Step is not reachable, refused or failed the task, or sent a reply this client does not accept."""


def _base_url() -> str:
    url = os.environ.get("ABLETON_MCP_ACESTEP_URL", DEFAULT_URL).rstrip("/")
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError(f"ABLETON_MCP_ACESTEP_URL must be an http or https URL, got {url!r}")
    return url


def _key_scale(key: str) -> str:
    """'a minor' / 'C# major' -> ACE-Step's 'A Minor' / 'C# Major'. Anything else raises ValueError."""
    parts = key.split()
    if len(parts) != 2 or parts[1].lower() not in ("major", "minor"):
        raise ValueError(f"key must be a note and major or minor, like 'A minor' or 'C major', got {key!r}")
    parse_root(parts[0])
    return f"{parts[0][0].upper()}{parts[0][1:]} {parts[1].capitalize()}"


def _request(base: str, path: str, body: dict | None = None):
    """Open base+path (POST with JSON when body is given). Maps network and HTTP errors to AceStepError."""
    headers = {}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    api_key = os.environ.get("ACESTEP_API_KEY")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(base + path, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        return urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S)
    except urllib.error.HTTPError as e:  # subclass of URLError, so it must come first
        if e.code == 401:
            raise AceStepError("ACE-Step needs an API key: set ACESTEP_API_KEY.") from None
        if e.code == 429:
            raise AceStepError("ACE-Step is busy; try again in a minute.") from None
        try:
            detail = json.loads(e.read()).get("detail")
        except (ValueError, AttributeError):
            detail = None
        raise AceStepError(f"ACE-Step answered HTTP {e.code}: {detail or e.reason}") from None
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        raise AceStepError(
            f"ACE-Step is not running at {base}. Start it in its folder with `uv run acestep-api`, then try again."
        ) from None


def _post(base: str, path: str, body: dict) -> dict:
    """POST and return the reply; a reply without `data` is an error."""
    with _request(base, path, body) as r:
        try:
            reply = json.load(r)
        except ValueError:
            raise AceStepError(f"ACE-Step sent a reply to {path} that is not JSON.") from None
        except (http.client.HTTPException, ConnectionError, TimeoutError) as e:
            raise AceStepError(f"The reply from ACE-Step to {path} broke off ({e!r}); try again.") from None
    if not isinstance(reply, dict) or reply.get("data") is None:
        error = reply.get("error") or reply.get("detail") if isinstance(reply, dict) else None
        raise AceStepError(f"ACE-Step refused {path}: {error or reply}")
    return reply


def generate(
    name: str,
    prompt: str,
    seconds: float = 30.0,
    bpm: int | None = None,
    key: str | None = None,
    lyrics: str | None = None,
    seed: int | None = None,
    directory: Path = AUDIO_DIR,
    timeout_s: float = 600,
    poll_s: float = 2.0,
) -> dict:
    """Make <directory>/<name>.wav from the prompt. Never overwrites a file.
    Returns {"path", "seconds", "bpm", "key", "seed"}, read from what ACE-Step reports it made.
    Raises ValueError for bad input (before any HTTP call) and AceStepError for server-side problems."""
    if not _SAFE_NAME.fullmatch(name):
        raise ValueError("name may only contain letters, digits, space, '_' and '-' (max 64)")
    if not prompt.strip():
        raise ValueError("prompt must describe the sound, e.g. 'deep house loop, warm chords, 909 hats'")
    if not 10 <= seconds <= 600:
        raise ValueError("seconds must be 10 to 600; for a shorter loop, make more bars and trim it with set_clip")
    if bpm is not None and not 30 <= bpm <= 300:
        raise ValueError("bpm must be 30 to 300")
    key_scale = _key_scale(key) if key is not None else None
    base = _base_url()
    path = directory / f"{name}.wav"
    if path.exists():  # no undo for files, so never replace one
        raise ValueError(f"{path.name} already exists; pick another name")
    directory.mkdir(parents=True, exist_ok=True)

    body = {
        "prompt": prompt,
        "audio_duration": seconds,
        "time_signature": "4",
        "lyrics": "[Instrumental]" if lyrics is None else lyrics,  # API.md names no instrumental flag; this gave no vocals in a manual check (2026-12-14)
        "batch_size": 1,
        "audio_format": "wav",
        "use_random_seed": seed is None,
    }
    if bpm is not None:
        body["bpm"] = bpm
    if key_scale is not None:
        body["key_scale"] = key_scale
    if seed is not None:
        body["seed"] = seed

    try:
        task_id = _post(base, "/release_task", body)["data"]["task_id"]
        deadline = time.monotonic() + timeout_s
        while True:
            reply = _post(base, "/query_result", {"task_id_list": [task_id]})
            item = reply["data"][0]
            if item["status"] == 1:
                break
            if item["status"] == 2:  # API.md documents no failure field: try the item's, then the wrapper's
                raise AceStepError(item.get("error") or reply.get("error") or "ACE-Step could not make this audio.")
            if time.monotonic() >= deadline:
                raise AceStepError(
                    f"ACE-Step did not finish task {task_id} within {timeout_s:g} s. "
                    "The task keeps running there, but this file is not saved."
                )
            time.sleep(poll_s)
        made = json.loads(item["result"])[0]
        file_ref, metas = made["file"], made.get("metas") or {}
        seed_used = int(str(made["seed_value"]).split(",")[0])
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise AceStepError(f"ACE-Step sent a reply this tool does not understand ({e!r}).") from None

    if not isinstance(file_ref, str) or not file_ref.startswith("/v1/audio?"):  # trust boundary: stay on base
        raise AceStepError(f"ACE-Step gave an unexpected file location {file_ref!r}; not downloading it.")
    part = directory / f"{name}.wav.part"
    try:
        with _request(base, file_ref) as r, open(part, "wb") as out:
            shutil.copyfileobj(r, out)
            if r.length:  # read(n) does not raise when the server closes early: bytes still owed = broken download
                raise http.client.IncompleteRead(b"", r.length)
        # ponytail: exists-check + rename is not atomic; two calls with one name at once can replace a file.
        # Fine for one user and one agent; use os.link + unlink if that ever changes.
        if path.exists():
            raise ValueError(f"{path.name} appeared while generating; pick another name")
        part.rename(path)
    except (http.client.HTTPException, ConnectionError, TimeoutError) as e:
        part.unlink(missing_ok=True)
        raise AceStepError(f"The download from ACE-Step broke off ({e!r}); try again.") from None
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return {
        "path": str(path),
        "seconds": metas.get("duration"),
        "bpm": metas.get("bpm"),
        "key": metas.get("keyscale"),
        "seed": seed_used,
    }
