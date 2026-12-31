"""One question to an AI model that sees pictures: Claude through Anthropic's SDK, or any OpenAI-compatible server (a
local one, or another company's). The rest of robocheck does not know which it is.

Keys are kept outside the data folder, which may be a public repo: ~/.config/robocheck/keys.json, readable by the user
only, one key per server address, so a key goes only to the server it was entered for. Only a saved key is used, and
only Anthropic's own address for Claude, never what the SDKs find in the environment. OpenAI-compatible servers need
requirements-label.txt.
"""
import base64
import importlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

CLAUDE = "claude-opus-5-6"
ANTHROPIC = "https://api.anthropic.com"
MAX_TOKENS = 64_000  # thinking and the answer together
PRICES = {"claude-opus-5-6": (4.0, 20.0), "claude-sonnet-5-6": (2.0, 10.0)}  # US$ per million tokens in, out (Dec 2026)


class CantAsk(Exception):
    """No question gets through (no key, no network, no credit), so a run stops; the message says what to do."""


class NoAnswer(Exception):
    """The model gave no answer to this question, and asking the same again won't help."""


class BadAnswer(ValueError):
    """The answer can't be used; asking again, with the reason, may help."""


class Model(NamedTuple):
    name: str = CLAUDE
    server: str | None = None  # an OpenAI-compatible address such as http://localhost:11434/v1; None: Claude

    @property
    def address(self) -> str:
        return (self.server or ANTHROPIC).rstrip("/")

    @property
    def local(self) -> bool:
        """The server is on this computer, so nothing leaves it."""
        return urlsplit(self.address).hostname in ("localhost", "127.0.0.1", "::1")


class Answer(NamedTuple):
    data: dict
    model: str  # the model that answered, as the server names it
    tokens_in: int
    tokens_out: int


def cost(model: str, tokens_in: int, tokens_out: int) -> float | None:
    """US$ at list price; None for a model whose price is not known here."""
    price = PRICES.get(model)
    return (tokens_in * price[0] + tokens_out * price[1]) / 1e6 if price else None


# ---------------------------------------------------------------- keys

def keys_file() -> Path:
    return Path.home() / ".config" / "robocheck" / "keys.json"


def saved_keys() -> dict[str, str]:
    path = keys_file()
    return json.loads(path.read_text()) if path.exists() else {}


def save_key(address: str, key: str | None) -> None:
    """Save the address's key, or remove it (None)."""
    path = keys_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    keys = {a: k for a, k in {**saved_keys(), address.rstrip("/"): key}.items() if k is not None}
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(keys, f, indent=1)
    tmp.replace(path)


def save_claude_key(key: str) -> None:
    """Save an Anthropic API key once Anthropic accepts it for the model; CantAsk says why not. Sends only the key."""
    key, model = key.strip(), Model()
    if not key or not key.isascii() or any(c.isspace() for c in key):
        raise CantAsk("that is not an API key; copy the whole key, with no spaces")
    _need("anthropic")
    import anthropic

    try:
        anthropic.Anthropic(api_key=key, base_url=model.address).models.retrieve(model.name)
    except (anthropic.APIStatusError, anthropic.APIConnectionError) as err:
        raise _refused(err, model) from err
    save_key(model.address, key)


# ---------------------------------------------------------------- asking

def _need(package: str) -> None:
    importlib.invalidate_caches()  # it may have been installed since the app started
    if importlib.util.find_spec(package) is None:  # named in full: make install may use another environment than the app's
        raise CantAsk(f"{package} is missing from the Python robocheck runs on; run {sys.executable} -m pip install {package}")


def ask(model: Model, system: str, parts: list[str | bytes], schema: dict) -> Answer:
    """Send parts (text, and JPEG pictures as bytes) in order and return the answer, JSON in the schema's shape. The
    caller still checks the values: a server may not enforce the schema."""
    _need("openai" if model.server else "anthropic")
    return (_ask_openai if model.server else _ask_claude)(model, system, parts, schema)


def _parsed(text: str | None) -> dict:
    try:
        data = json.loads(text or "")
    except json.JSONDecodeError as err:
        raise BadAnswer(f"the answer is not JSON ({err})") from err
    if not isinstance(data, dict):
        raise BadAnswer("the answer is not a JSON object")
    return data


def _refused(err, model: Model) -> CantAsk:
    """An SDK's error, of either package (both name them alike), as a line for the user."""
    kind, status = type(err).__name__, getattr(err, "status_code", None)
    if status in (401, 403):
        return CantAsk(f"{model.address} refused the API key; check it, or make a new one")
    if "credit balance is too low" in str(err):
        return CantAsk("Your Anthropic account has no API credit. Buy some at https://platform.claude.com/settings/billing, "
                       "then try again")
    if status == 404:
        return CantAsk(f"{model.address} has no model called {model.name}")
    if status == 429:
        return CantAsk(f"{model.address} is limiting how much you can send; wait a while, then run it again")
    if status is None:
        return CantAsk(f"no connection to {model.address} ({kind}); check the address and the network")
    return CantAsk(f"{model.address} answered with error {status}: {getattr(err, 'message', err)}")


def _ask_claude(model: Model, system: str, parts: list[str | bytes], schema: dict) -> Answer:
    import anthropic

    key = saved_keys().get(model.address)
    if key is None:
        raise CantAsk("no Anthropic API key; paste one on the Overview page, or run robocheck save-key")
    content = [{"type": "text", "text": p} if isinstance(p, str) else
               {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(p).decode()}}
               for p in parts]
    try:
        client = anthropic.Anthropic(api_key=key, base_url=model.address, max_retries=5)
        with client.beta.messages.stream(
                model=model.name, max_tokens=MAX_TOKENS, system=system, messages=[{"role": "user", "content": content}],
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
                # A declined request is answered by the model Anthropic picks for it; Answer.model says which.
                betas=["server-side-fallback-2026-07-01"], fallbacks="default") as stream:
            said = stream.get_final_message()
    except (anthropic.APIStatusError, anthropic.APIConnectionError) as err:
        raise _refused(err, model) from err
    if said.stop_reason == "refusal":
        raise NoAnswer("the model declined to label this episode")
    if said.stop_reason == "max_tokens":
        raise NoAnswer(f"the answer was cut off at {MAX_TOKENS:,} tokens")
    if said.stop_reason is None:
        raise BadAnswer("the connection broke off before the answer was complete")
    if said.stop_reason != "end_turn":
        raise BadAnswer(f"the answer did not fit the asked shape ({said.stop_reason})")
    text = next((b.text for b in reversed(said.content) if b.type == "text"), None)
    return Answer(_parsed(text), said.model, said.usage.input_tokens, said.usage.output_tokens)


def _ask_openai(model: Model, system: str, parts: list[str | bytes], schema: dict) -> Answer:
    import openai

    content = [{"type": "text", "text": p} if isinstance(p, str) else
               {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(p).decode()}}
               for p in parts]
    # Never the SDK's own OPENAI_API_KEY: it may belong to another server. Local servers need none.
    key = saved_keys().get(model.address, "none")
    try:
        said = openai.OpenAI(api_key=key, base_url=model.address, max_retries=5).chat.completions.create(
            model=model.name, messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
            response_format={"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}})
    except (openai.APIStatusError, openai.APIConnectionError) as err:
        raise _refused(err, model) from err
    if not said.choices:
        raise BadAnswer("the server sent no answer")
    choice = said.choices[0]
    if choice.message.refusal or choice.finish_reason == "content_filter":
        raise NoAnswer("the model declined to label this episode")
    if choice.finish_reason == "length":
        raise NoAnswer("the answer was cut off; the server allows too few tokens")
    used = said.usage
    return Answer(_parsed(choice.message.content), said.model, used.prompt_tokens if used else 0,
                  used.completion_tokens if used else 0)
