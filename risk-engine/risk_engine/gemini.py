"""Gemini client for the Stage 6C analyses (OpenAI-compatible chat endpoint, standard library only).

Key handling (spec 6.5), enforced by construction:
- the key is read from GEMINI_API_KEY (or passed in) and goes only into the Authorization header;
- this module never logs, prints or stores anything: not the key, not requests, not responses;
- errors are built only from our own words, HTTP status codes and a fixed-pattern status label, never from a
  response body (bodies can echo the request); `repr()` hides the key; endpoints never return it.

Model order: newest Flash first, falling back down the chain. A model is skipped for the rest of this client's life
after 401/403/404 or a quota error (429 / RESOURCE_EXHAUSTED); a temporary failure (5xx, timeout) is retried once.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
MODELS = ("gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite")
_STATUS_LABEL = re.compile(r"^[A-Z][A-Z_]{2,39}$")


class GeminiError(Exception):
    """`code`: not_configured | all_models_failed | bad_request | invalid_json | truncated. Message is safe to log."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Reply:
    text: str
    model: str
    truncated: bool = False


def default_transport(url: str, headers: dict, body: bytes, timeout: float) -> tuple[int, bytes]:
    """(status, body). Network failures raise OSError subclasses; HTTP errors return their status."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read()
        finally:
            e.close()


def _status_label(body: bytes) -> str:
    """Google's error.status (e.g. RESOURCE_EXHAUSTED) if it looks like a plain label; never free text."""
    try:
        d = json.loads(body)
        d = d[0] if isinstance(d, list) and d else d
        label = (d.get("error") or {}).get("status") or ""
        return label if isinstance(label, str) and _STATUS_LABEL.match(label) else ""
    except (ValueError, AttributeError):
        return ""


def extract_json(text: str):
    """Parse a JSON object from a reply, tolerating ```json fences and stray words around it."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I)
    try:
        return json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a >= 0 and b > a:
            return json.loads(t[a:b + 1])
        raise


class GeminiClient:
    def __init__(self, api_key: str | None = None, models: tuple[str, ...] = MODELS, transport: Callable | None = None,
                 timeout: float = 180, sleep: Callable[[float], None] = time.sleep, base_url: str = BASE_URL):
        self._key = (api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")).strip()
        self.models, self.timeout, self.base_url = tuple(models), timeout, base_url
        self._transport, self._sleep = transport or default_transport, sleep
        self.dead: dict[str, str] = {}                 # model -> why it is skipped (a code, never a body)

    def __repr__(self) -> str:
        return f"GeminiClient(models={self.models}, configured={bool(self._key)})"

    @property
    def configured(self) -> bool:
        return bool(self._key)

    # ---------- one request, with model fallback ----------
    def chat(self, system: str, user: str, json_mode: bool = False, max_tokens: int = 16384,
             temperature: float = 0.2, extra_messages: list[dict] | None = None) -> Reply:
        if not self._key:
            raise GeminiError("not_configured", "GEMINI_API_KEY is not set")
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}] + (extra_messages or [])
        failures: list[str] = []
        for model in self.models:
            if model in self.dead:
                failures.append(f"{model}={self.dead[model]}")
                continue
            payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
            body = json.dumps(payload).encode()
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._key}"}
            outcome = None
            for attempt in (1, 2):
                try:
                    status, raw = self._transport(self.base_url, headers, body, self.timeout)
                except (OSError, TimeoutError):
                    status, raw = 0, b""                      # network trouble: treated like a temporary failure
                if status == 200:
                    return self._parse(raw, model)
                label = _status_label(raw)
                if status in (401, 403, 404) or status == 429 or label == "RESOURCE_EXHAUSTED":
                    self.dead[model] = f"{status}{'/' + label if label else ''}"
                    outcome = self.dead[model]
                    break                                      # next model
                if status == 0 or status >= 500 or status == 408:
                    outcome = f"{status or 'network'}"
                    if attempt == 1:
                        self._sleep(2)
                        continue                               # one retry on the same model
                    break
                outcome = f"{status}{'/' + label if label else ''}"        # 400 and the like: this model won't do
                break
            failures.append(f"{model}={outcome}")
        raise GeminiError("all_models_failed", "no Gemini model answered: " + ", ".join(failures))

    @staticmethod
    def _parse(raw: bytes, model: str) -> Reply:
        try:
            d = json.loads(raw)
            ch = d["choices"][0]
            return Reply(text=ch["message"]["content"] or "", model=model, truncated=(ch.get("finish_reason") == "length"))
        except (ValueError, KeyError, IndexError, TypeError):
            raise GeminiError("all_models_failed", f"{model} returned an unreadable response") from None

    # ---------- structured output: validated, one retry, never half-stored ----------
    def chat_json(self, system: str, user: str, validate: Callable[[dict], None] | None = None,
                  max_tokens: int = 16384, temperature: float = 0.2) -> tuple[dict, str]:
        """Returns (data, model). `validate(data)` raises ValueError when the structure is wrong.
        A bad answer gets one retry that tells the model what was wrong; a second failure raises GeminiError."""
        extra: list[dict] | None = None
        problem = ""
        for attempt in (1, 2):
            reply = self.chat(system, user, json_mode=True, max_tokens=max_tokens, temperature=temperature,
                              extra_messages=extra)
            try:
                if reply.truncated:
                    raise ValueError("the answer was cut off before the JSON ended")
                data = extract_json(reply.text)
                if not isinstance(data, dict):
                    raise ValueError("the answer must be a JSON object")
                if validate:
                    validate(data)
                return data, reply.model
            except ValueError as e:
                problem = str(e)[:300]
                extra = [{"role": "assistant", "content": reply.text[:4000]},
                         {"role": "user", "content": f"That answer was not valid: {problem}. "
                          "Reply again with only the corrected JSON object."}]
        code = "truncated" if "cut off" in problem else "invalid_json"
        raise GeminiError(code, f"Gemini did not return valid JSON after a retry ({problem[:120]})")


def require_keys(*keys: str) -> Callable[[dict], None]:
    """A validator: every key must be present in the object."""
    def check(d: dict):
        missing = [k for k in keys if k not in d]
        if missing:
            raise ValueError("missing keys: " + ", ".join(missing))
    return check
