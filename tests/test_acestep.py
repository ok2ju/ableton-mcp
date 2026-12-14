import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ableton_mcp.acestep import AceStepError, generate

WAV = b"RIFF" + b"\x00" * 1000


class FakeAceStep:
    """A fake ACE-Step server in a thread. `statuses` are answered to /query_result in order (last one repeats)."""

    def __init__(self):
        self.requests = []  # (method, path, headers, json body or None)
        self.statuses = [0, 0, 1]
        self.release_code = 200
        self.release_body = {"detail": "bad request"}
        self.failed_item_error = None
        self.file = "/v1/audio?path=out.wav"
        self.cut_download = False
        self.get_code = 200
        self.release_raw = None
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append(("POST", self.path, dict(self.headers), body))
                if self.path == "/release_task":
                    if fake.release_raw is not None:
                        return self._reply(200, fake.release_raw)
                    if fake.release_code != 200:
                        return self._reply(fake.release_code, fake.release_body)
                    return self._reply(200, {"data": {"task_id": "t-1", "status": "queued"}, "code": 200, "error": None})
                status = fake.statuses.pop(0) if len(fake.statuses) > 1 else fake.statuses[0]
                item = {"task_id": "t-1", "status": status, "result": ""}
                if status == 1:
                    item["result"] = json.dumps([{
                        "file": fake.file,
                        "metas": {"bpm": 124, "duration": 15.5, "keyscale": "A Minor"},
                        "seed_value": "4242,99",
                    }])
                if status == 2 and fake.failed_item_error:
                    item["error"] = fake.failed_item_error
                self._reply(200, {"data": [item], "code": 200, "error": None})

            def do_GET(self):
                fake.requests.append(("GET", self.path, dict(self.headers), None))
                if fake.get_code != 200:
                    return self._reply(fake.get_code, {"detail": "no such file"})
                self.send_response(200)
                self.send_header("Content-Length", str(len(WAV)))
                self.end_headers()
                self.wfile.write(WAV[: len(WAV) // 2] if fake.cut_download else WAV)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def bodies(self, path):
        return [r[3] for r in self.requests if r[1] == path]


@pytest.fixture
def fake(monkeypatch):
    f = FakeAceStep()
    monkeypatch.setenv("ABLETON_MCP_ACESTEP_URL", f.url)
    monkeypatch.delenv("ACESTEP_API_KEY", raising=False)
    yield f
    f.server.shutdown()
    f.server.server_close()


def _gen(tmp_path, **kw):
    args = {"name": "loop", "prompt": "deep house loop", "directory": tmp_path, "poll_s": 0.01, **kw}
    return generate(**args)


def test_happy_path(fake, tmp_path):
    result = _gen(tmp_path, seconds=15.5, bpm=124, key="a minor")

    [body] = fake.bodies("/release_task")
    assert body["prompt"] == "deep house loop"
    assert body["audio_duration"] == 15.5
    assert body["bpm"] == 124
    assert body["key_scale"] == "A Minor"
    assert body["time_signature"] == "4"
    assert body["batch_size"] == 1
    assert body["audio_format"] == "wav"
    assert fake.bodies("/query_result") == [{"task_id_list": ["t-1"]}] * 3
    assert [r[1] for r in fake.requests if r[0] == "GET"] == ["/v1/audio?path=out.wav"]
    assert (tmp_path / "loop.wav").read_bytes() == WAV
    assert result == {"path": str(tmp_path / "loop.wav"), "seconds": 15.5, "bpm": 124, "key": "A Minor", "seed": 4242}


def test_result_comes_from_metas_not_request(fake, tmp_path):
    result = _gen(tmp_path, seconds=20, bpm=90, key="C major")
    assert (result["seconds"], result["bpm"], result["key"]) == (15.5, 124, "A Minor")


def test_seed_given_and_random(fake, tmp_path):
    _gen(tmp_path, seed=7)
    _gen(tmp_path, name="loop2")
    given, rand = fake.bodies("/release_task")
    assert given["use_random_seed"] is False and given["seed"] == 7
    assert rand["use_random_seed"] is True and "seed" not in rand


def test_lyrics(fake, tmp_path):
    _gen(tmp_path)
    _gen(tmp_path, name="song", lyrics="[Verse 1]\nla la")
    inst, sung = fake.bodies("/release_task")
    assert inst["lyrics"] == "[Instrumental]"
    assert sung["lyrics"] == "[Verse 1]\nla la"


def test_failed_task_with_and_without_error_text(fake, tmp_path):
    fake.statuses = [2]
    fake.failed_item_error = "out of memory"
    with pytest.raises(AceStepError, match="out of memory"):
        _gen(tmp_path)
    fake.failed_item_error = None
    with pytest.raises(AceStepError, match="^ACE-Step could not make this audio.$"):
        _gen(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_timeout_names_task(fake, tmp_path):
    fake.statuses = [0]
    with pytest.raises(AceStepError, match="t-1"):
        _gen(tmp_path, timeout_s=0.1)
    assert list(tmp_path.iterdir()) == []


def test_connection_refused(monkeypatch, tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # closed again on exit, so nothing listens there
    url = f"http://127.0.0.1:{port}"
    monkeypatch.setenv("ABLETON_MCP_ACESTEP_URL", url)
    with pytest.raises(AceStepError) as e:
        _gen(tmp_path)
    assert url in str(e.value) and "uv run acestep-api" in str(e.value)


@pytest.mark.parametrize(
    "code, body, text",
    [(401, {"detail": "no"}, "ACESTEP_API_KEY"), (429, {"detail": "full"}, "busy"), (500, {"detail": "GPU on fire"}, "GPU on fire")],
)
def test_http_errors(fake, tmp_path, code, body, text):
    fake.release_code, fake.release_body = code, body
    with pytest.raises(AceStepError, match=text):
        _gen(tmp_path)


def test_api_key_header(fake, tmp_path, monkeypatch):
    _gen(tmp_path)
    assert all("Authorization" not in r[2] for r in fake.requests)
    fake.requests.clear()
    monkeypatch.setenv("ACESTEP_API_KEY", "k")
    _gen(tmp_path, name="loop2")
    assert {r[2].get("Authorization") for r in fake.requests} == {"Bearer k"}


@pytest.mark.parametrize("file", ["http://evil/x", "/etc/passwd"])
def test_bad_file_location_is_refused(fake, tmp_path, file):
    fake.file = file
    with pytest.raises(AceStepError, match="unexpected file location"):
        _gen(tmp_path)
    assert not any(r[0] == "GET" for r in fake.requests)
    assert list(tmp_path.iterdir()) == []


def test_broken_download_leaves_no_file(fake, tmp_path):
    fake.cut_download = True
    with pytest.raises(AceStepError, match="broke off"):
        _gen(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_download_http_error_leaves_no_file(fake, tmp_path):
    fake.get_code = 404
    with pytest.raises(AceStepError, match="no such file"):
        _gen(tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("raw", [{"data": None, "error": "queue closed"}, {"detail": "nope"}])
def test_reply_without_data_is_refused(fake, tmp_path, raw):
    fake.release_raw = raw
    with pytest.raises(AceStepError, match="refused /release_task"):
        _gen(tmp_path)


@pytest.mark.parametrize(
    "kw",
    [
        {"seconds": 5},
        {"seconds": 601},
        {"bpm": 20},
        {"key": "H minor"},
        {"key": "A dorian"},
        {"prompt": "  "},
        {"name": "../x"},
    ],
)
def test_bad_input_sends_nothing(fake, tmp_path, kw):
    with pytest.raises(ValueError):
        _gen(tmp_path, **kw)
    assert fake.requests == []


def test_bad_url_scheme_sends_nothing(fake, tmp_path, monkeypatch):
    monkeypatch.setenv("ABLETON_MCP_ACESTEP_URL", "file:///x")
    with pytest.raises(ValueError, match="http or https"):
        _gen(tmp_path)
    assert fake.requests == []


def test_existing_file_is_never_overwritten(fake, tmp_path):
    (tmp_path / "loop.wav").write_bytes(b"mine")
    with pytest.raises(ValueError, match="already exists"):
        _gen(tmp_path)
    assert fake.requests == []
    assert (tmp_path / "loop.wav").read_bytes() == b"mine"
