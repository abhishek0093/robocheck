"""A stand-in for Anthropic's API on this computer: it speaks the Messages API's streaming format, so the real SDK in the
real background process can be tested with no key and no cost. It checks what a request must have, then gives the next
of its answers. It shows that robocheck asks and reads correctly, not how well Claude labels."""
import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KEY = "a-test-key-that-opens-nothing"
NO_CREDIT = (400, "invalid_request_error", "Your credit balance is too low to access the Anthropic API.")


class ClaudeServer:
    """answers: what to give, in order, the last one again and again: a dict (the JSON answer), (status, type, message) for an
    error, "refusal", or "drop" to close the connection in the middle. hold: set it to let answers out."""

    def __init__(self, answers):
        self.answers, self.requests, self.problems = list(answers), [], []
        self.hold = threading.Event()
        self.hold.set()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def reply(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def error(self, status, kind, message):
                self.reply(status, {"type": "error", "error": {"type": kind, "message": message}})

            def signed_in(self):
                if self.headers.get("authorization") == f"Bearer {KEY}":  # as anthropic 2.x sends a key
                    return True
                self.error(401, "authentication_error", "invalid API key")
                return False

            def do_GET(self):
                if self.signed_in():
                    name = self.path.split("/")[-1].split("?")[0]
                    self.reply(200, {"type": "model", "id": name, "display_name": name, "created_at": "2026-12-01T00:00:00Z"})

            def do_POST(self):
                asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
                if not self.signed_in():
                    return
                outer.requests.append(asked)
                outer.problems += check(asked, self.headers, self.path)
                outer.hold.wait(30)
                answer = outer.answers.pop(0) if len(outer.answers) > 1 else outer.answers[0]
                if isinstance(answer, tuple):
                    return self.error(*answer)
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("connection", "close")
                self.end_headers()
                for event in events(asked["model"], answer):
                    if answer == "drop" and event["type"] == "content_block_delta":
                        break
                    self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
                    self.wfile.flush()
                self.close_connection = True

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.hold.set()
        self.server.shutdown()
        self.server.server_close()


def check(asked: dict, headers, path: str) -> list[str]:
    """What is wrong with a request, by the API's documentation."""
    wrong = [f"no {k}" for k in ("model", "max_tokens", "messages") if k not in asked]
    wrong += [f"no {h} header" for h in ("anthropic-version", "anthropic-beta") if not headers.get(h)]
    if not path.startswith("/v1/messages"):
        wrong.append(path)
    if asked.get("stream") is not True:
        wrong.append("not streamed")
    if asked.get("output_config", {}).get("format", {}).get("type") != "json_schema":
        wrong.append("no answer format")
    pictures = [p for p in asked["messages"][0]["content"] if p["type"] == "image"]
    if not pictures or any(p["source"]["media_type"] != "image/jpeg" or base64.b64decode(p["source"]["data"])[:2] != b"\xff\xd8"
                           for p in pictures):
        wrong.append("pictures that are not JPEG")
    return wrong


def events(model: str, answer) -> list[dict]:
    refused = answer == "refusal"
    text = "" if refused else json.dumps(answer)
    blocks = [] if refused else [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "c2ln"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        *({"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": text[i:i + 20]}}
          for i in range(0, len(text), 20)),
        {"type": "content_block_stop", "index": 1}]
    return [
        {"type": "message_start", "message": {"id": "msg_test", "type": "message", "role": "assistant", "model": model, "content": [],
                                              "stop_reason": None, "stop_sequence": None,
                                              "usage": {"input_tokens": 1000, "output_tokens": 1}}},
        {"type": "ping"}, *blocks,
        {"type": "message_delta", "delta": {"stop_reason": "refusal" if refused else "end_turn", "stop_sequence": None},
         "usage": {"output_tokens": 100}},
        {"type": "message_stop"}]


def use(server: ClaudeServer, folder: Path, monkeypatch) -> None:
    """Point robocheck at the stand-in, here and in the processes it starts, with a home folder of its own for the key. The
    product has no setting for the address: a key goes to Anthropic only."""
    from robocheck import llm

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "sitecustomize.py").write_text(f"from robocheck import llm\nllm.ANTHROPIC = {server.url!r}\n")
    repo = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("PYTHONPATH", f"{folder}:{repo}")
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setattr(llm, "ANTHROPIC", server.url)
