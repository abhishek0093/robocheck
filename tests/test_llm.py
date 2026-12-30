"""One question to an AI model, over HTTP to a stand-in server on this computer: what is sent, how each kind of answer
and failure reads, and that a key goes only to the server it was saved for."""
import json
import re
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from robocheck import llm

pytest.importorskip("anthropic"), pytest.importorskip("openai")
SCHEMA = {"type": "object", "properties": {"steps": {"type": "array"}}}
SECRET = "not-a-real-key"


def claude(text='{"steps": []}', stop="end_turn"):
    events = [{"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "content": [],
               "model": "claude-answering", "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 70, "output_tokens": 1}}},
              {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
              {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
              {"type": "content_block_stop", "index": 0},
              {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 9}},
              {"type": "message_stop"}]
    return 200, "text/event-stream", "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


def other(text='{"steps": []}', stop="stop", refusal=None):
    return 200, "application/json", json.dumps({
        "id": "c", "object": "chat.completion", "created": 0, "model": "other-answering",
        "choices": [{"index": 0, "finish_reason": stop, "message": {"role": "assistant", "content": text, "refusal": refusal}}],
        "usage": {"prompt_tokens": 70, "completion_tokens": 9, "total_tokens": 79}})


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A stand-in server: set .reply, read .asked. HOME is empty, and no key or sign-in of this computer is used."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "belongs-elsewhere")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "null")
            web.asked.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
            status, kind, text = web.reply
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("x-should-retry", "false")
            self.end_headers()
            self.wfile.write(text.encode())

        do_GET = do_POST

        def log_message(self, *args):
            pass

    web = HTTPServer(("127.0.0.1", 0), Handler)
    web.asked, web.address = [], f"http://127.0.0.1:{web.server_port}"
    monkeypatch.setattr(llm, "ANTHROPIC", web.address)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    yield web
    web.shutdown()
    web.server_close()


def models(web):
    return llm.Model(), llm.Model("qwen", web.address + "/v1")


def test_claude_gets_the_pictures_the_shape_and_its_own_key(server):
    llm.save_key(server.address + "/", SECRET)
    server.reply = claude('{"steps": [1]}')
    got = llm.ask(llm.Model(), "Be exact.", ["guide", b"\xff\xd8"], SCHEMA)
    assert got == llm.Answer({"steps": [1]}, "claude-answering", 70, 9)
    path, headers, body = server.asked[0]
    assert path.startswith("/v1/messages") and headers["authorization"] == f"Bearer {SECRET}"
    assert body["model"] == "claude-opus-5-6" and body["system"] == "Be exact." and body["output_config"]["format"]["schema"] == SCHEMA
    text, picture = body["messages"][0]["content"]
    assert text == {"type": "text", "text": "guide"}
    assert picture["source"] == {"type": "base64", "media_type": "image/jpeg", "data": "/9g="}


def test_another_server_gets_the_same_and_never_a_key_saved_for_another_address(server):
    llm.save_key(server.address, SECRET)
    server.reply = other('{"steps": [1]}')
    model = llm.Model("qwen", server.address + "/v1")
    assert llm.ask(model, "Be exact.", ["guide", b"\xff\xd8"], SCHEMA) == llm.Answer({"steps": [1]}, "other-answering", 70, 9)
    path, headers, body = server.asked[0]
    assert path == "/v1/chat/completions" and headers["authorization"] == "Bearer none"
    assert SECRET not in str(server.asked) and "belongs-elsewhere" not in str(server.asked)
    assert body["messages"][1]["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,/9g="
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    llm.save_key(server.address + "/v1", "its-own")
    llm.ask(model, "", ["guide"], SCHEMA)
    assert server.asked[1][1]["authorization"] == "Bearer its-own"


@pytest.mark.parametrize("which, reply, kind, says", [
    (0, claude(stop="refusal"), llm.NoAnswer, "declined"),
    (0, claude('{"st', stop="max_tokens"), llm.NoAnswer, "cut off"),
    (0, claude(stop="schema_enforcement_failed"), llm.BadAnswer, "did not fit"),
    (0, claude("Sure!"), llm.BadAnswer, "not JSON"),
    (0, claude("[1]"), llm.BadAnswer, "not a JSON object"),
    (1, other(None, refusal="no"), llm.NoAnswer, "declined"),
    (1, other('{"st', stop="length"), llm.NoAnswer, "cut off"),
    (1, other("Sure!"), llm.BadAnswer, "not JSON"),
    *[(w, (status, "application/json", '{"error": {"type": "x", "message": "why it failed"}}'), llm.CantAsk, says)
      for w in (0, 1) for status, says in ((401, "refused the API key"), (404, "has no model called"), (429, "is limiting"),
                                           (400, "error 400: .*why it failed"))],
    (0, (400, "application/json", '{"error": {"type": "invalid_request_error", "message": "Your credit balance is too low to access the Anthropic API."}}'),
     llm.CantAsk, "^Your Anthropic account has no API credit. Buy some at https://platform.claude.com/settings/billing, then "),
])
def test_an_answer_or_error_that_is_no_use_says_so(server, which, reply, kind, says):
    llm.save_key(server.address, SECRET)
    server.reply = reply
    with pytest.raises(kind, match=says) as err:
        llm.ask(models(server)[which], "", ["guide"], SCHEMA)
    assert SECRET not in str(err.value) and len(server.asked) == 1


def test_no_key_no_network_or_no_package_is_said_plainly(server, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "belongs-elsewhere")  # only a pasted key is used
    with pytest.raises(llm.CantAsk, match="no Anthropic API key; paste one"):
        llm.ask(llm.Model(), "", ["guide"], SCHEMA)
    assert server.asked == []
    openai = pytest.importorskip("openai")
    real = openai.OpenAI
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: real(**{**kw, "max_retries": 0}))
    with pytest.raises(llm.CantAsk, match="no connection to http://127.0.0.1:9"):
        llm.ask(llm.Model("qwen", "http://127.0.0.1:9"), "", ["guide"], SCHEMA)
    monkeypatch.setattr(llm.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(llm.CantAsk, match=re.escape(f"anthropic is missing from the Python robocheck runs on; run {sys.executable} -m pip install anthropic")):
        llm.ask(llm.Model(), "", ["guide"], SCHEMA)


def test_keys_are_kept_outside_the_repo_and_readable_by_the_user_only(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    llm.save_key("https://a.example/v1/", "one")
    llm.save_key("https://b.example", "two")
    path = tmp_path / ".config" / "robocheck" / "keys.json"
    assert llm.saved_keys() == {"https://a.example/v1": "one", "https://b.example": "two"}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and [p.name for p in path.parent.iterdir()] == ["keys.json"]


def test_a_claude_key_is_saved_only_once_anthropic_accepts_it(server):
    for bad in ("", "two words", "k\u00e9y"):
        with pytest.raises(llm.CantAsk, match="not an API key"):
            llm.save_claude_key(bad)
    assert server.asked == []
    server.reply = (401, "application/json", '{"error": {"type": "authentication_error", "message": "invalid"}}')
    with pytest.raises(llm.CantAsk, match="refused the API key") as err:
        llm.save_claude_key(SECRET)
    assert llm.saved_keys() == {} and SECRET not in str(err.value)
    server.reply = (200, "application/json", '{"type": "model", "id": "claude-opus-5-6", "display_name": "x", "created_at": "2026-01-01T00:00:00Z"}')
    llm.save_claude_key(f" {SECRET}\n")
    path, headers, body = server.asked[-1]
    assert path.startswith("/v1/models/claude-opus-5-6") and headers["authorization"] == f"Bearer {SECRET}" and body is None
    assert llm.saved_keys() == {server.address: SECRET}
    llm.save_key(server.address, None)
    assert llm.saved_keys() == {}


def test_which_servers_are_on_this_computer_and_what_an_answer_cost(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.example")  # a pasted key never goes there
    assert llm.Model().address == "https://api.anthropic.com" and not llm.Model().local
    assert llm.Model("m", "http://localhost:11434/v1").local and not llm.Model("m", "https://localhost.example/v1").local
    assert llm.cost("claude-opus-5-6", 1_000_000, 100_000) == pytest.approx(6.0) and llm.cost("qwen", 1, 1) is None
