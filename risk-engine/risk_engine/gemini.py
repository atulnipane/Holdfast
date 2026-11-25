"""Gemini client for the Stage 6C analyses (OpenAI-compatible chat endpoint, standard library only).

Key handling (spec 6.5), enforced by construction:
- the key is read from GEMINI_API_KEY (or passed in) and goes only into the Authorization header;
- this module never logs, prints or stores anything itself: not the key, not requests, not responses. An optional
  `observer` (v0.7.2, the AI call log) is handed each request's messages and settings, its status, its duration and,
  for a successful answer only, the reply body. It never sees the key or an error body;
- errors are built only from our own words, HTTP status codes and a fixed-pattern status label, never from a
  response body (bodies can echo the request); `repr()` hides the key; endpoints never return it.

Model order: newest Flash first, falling back down the chain. A model is skipped for the rest of this client's life
after 401/403/404 or its DAILY quota (429 / RESOURCE_EXHAUSTED). A temporary failure (5xx, 408, timeout, network) is
retried once, then the next model is tried. v0.7.2: a 429 is read for its quota type (only Google's quota name and
suggested wait, matched against fixed patterns): per minute → wait (at most 60 s) and retry once; per day → skipped;
unknown → wait 60 s and retry once, and a second 429 counts as the daily quota.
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
_QUOTA_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,120}$")
_DELAY = re.compile(r"^(\d{1,4})(?:\.\d+)?s$")
MAX_QUOTA_WAIT = 60.0
TEMPORARY = "temporary"          # GeminiError code: every model tried failed only temporarily (5xx, 408, network, busy minute)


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


def call_with_deadline(fn, args: tuple, deadline: float | None):
    """Run fn(*args), but give up after `deadline` seconds in total (v0.8.1.1, FX3). urllib's own timeout covers each
    read, not finding and connecting to the server: on 21 Nov requests hung for 600 s although the limit was 180 s.
    A request that does not finish in time raises TimeoutError (a temporary failure: the next model is tried)."""
    if not deadline:
        return fn(*args)
    import threading
    box: dict = {}

    def run():
        try:
            box["r"] = fn(*args)
        except BaseException as e:            # handed to the caller below
            box["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(deadline)
    if t.is_alive():
        raise TimeoutError(f"no answer within {deadline:g} s")
    if "e" in box:
        raise box["e"]
    return box["r"]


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


def quota_info(body: bytes) -> tuple[str, float | None, str]:
    """For a 429: ('minute' | 'day' | '', suggested wait in seconds or None, the quota name). Reads only Google's
    QuotaFailure quotaId and RetryInfo retryDelay, each checked against a fixed pattern; never free text."""
    try:
        d = json.loads(body)
        d = d[0] if isinstance(d, list) and d else d
        details = (d.get("error") or {}).get("details") or []
    except (ValueError, AttributeError):
        return "", None, ""
    names, delay = [], None
    for item in details if isinstance(details, list) else []:
        if not isinstance(item, dict):
            continue
        for v in item.get("violations") or []:
            q = v.get("quotaId") if isinstance(v, dict) else None
            if isinstance(q, str) and _QUOTA_ID.match(q):
                names.append(q)
        rd = item.get("retryDelay")
        if isinstance(rd, str) and _DELAY.match(rd):
            delay = float(_DELAY.match(rd).group(1))
    joined = ",".join(names)
    kind = "day" if "PerDay" in joined else ("minute" if "PerMinute" in joined else "")
    return kind, delay, joined[:200]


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
                 timeout: float = 180, sleep: Callable[[float], None] = time.sleep, base_url: str = BASE_URL,
                 observer: Callable[[dict], None] | None = None, pace: Callable[[str], None] | None = None,
                 deadline: float | None = None):
        self._key = (api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")).strip()
        self.models, self.timeout, self.base_url = tuple(models), timeout, base_url
        self._transport, self._sleep = transport or default_transport, sleep
        self._observer, self._pace = observer, pace
        self.deadline = deadline                       # total seconds per request, connecting included (FX3)
        self.dead: dict[str, str] = {}                 # model -> why it is skipped (a code, never a body)
        self.temporary: dict[str, str] = {}            # model -> its last temporary failure in this client's last call
        self.failures: list[str] = []                  # "model=outcome" for every model tried in the last call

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
        self.failures, self.temporary = failures, {}
        for model in self.models:
            if model in self.dead:
                failures.append(f"{model}={self.dead[model]}")
                continue
            payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
            body = json.dumps(payload).encode()
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._key}"}
            outcome, retried_temporary, retried_quota = None, False, False
            while True:
                if self._pace:
                    self._pace(model)
                t0 = time.monotonic()
                try:
                    status, raw = call_with_deadline(self._transport, (self.base_url, headers, body,
                                                     min(self.timeout, self.deadline or self.timeout)), self.deadline)
                except (OSError, TimeoutError):
                    status, raw = 0, b""                      # network trouble: treated like a temporary failure
                ms = int((time.monotonic() - t0) * 1000)
                if status == 200:
                    self._observe(model, messages, temperature, max_tokens, json_mode, status, "ok", ms, raw=raw)
                    return self._parse(raw, model)
                label = _status_label(raw)
                if status == 429 or label == "RESOURCE_EXHAUSTED":
                    kind, delay, qname = quota_info(raw)
                    if kind == "day" or (retried_quota and kind != "minute"):
                        self._observe(model, messages, temperature, max_tokens, json_mode, status, "429/day", ms, quota=qname)
                        self.dead[model] = f"{status}{'/' + label if label else ''}" + ("/day" if kind == "day" else "")
                        outcome = self.dead[model]
                        break                                  # next model; this one is done for the day
                    if retried_quota:                          # a second per-minute 429: try the next model, not dead
                        self._observe(model, messages, temperature, max_tokens, json_mode, status, "429/minute", ms, quota=qname)
                        outcome = f"{status}/minute"
                        self.temporary[model] = outcome
                        break
                    wait = min(delay if delay is not None else MAX_QUOTA_WAIT, MAX_QUOTA_WAIT) if kind == "minute" else MAX_QUOTA_WAIT
                    self._observe(model, messages, temperature, max_tokens, json_mode, status,
                                  f"429/{kind or 'unknown'}", ms, quota=qname, retry_after=wait)
                    retried_quota = True
                    self._sleep(wait)
                    continue
                if status in (401, 403, 404):
                    self._observe(model, messages, temperature, max_tokens, json_mode, status, "refused", ms)
                    self.dead[model] = f"{status}{'/' + label if label else ''}"
                    outcome = self.dead[model]
                    break                                      # next model
                if status == 0 or status >= 500 or status == 408:
                    outcome = f"{status or 'network'}"
                    self._observe(model, messages, temperature, max_tokens, json_mode, status, f"temporary/{outcome}", ms)
                    if not retried_temporary:
                        retried_temporary = True
                        self._sleep(2)
                        continue                               # one retry on the same model
                    self.temporary[model] = outcome
                    break
                outcome = f"{status}{'/' + label if label else ''}"        # 400 and the like: this model won't do
                self._observe(model, messages, temperature, max_tokens, json_mode, status, "rejected", ms)
                break
            failures.append(f"{model}={outcome}")
        if self.temporary and all(m in self.temporary or m in self.dead for m in self.models):
            # only temporary trouble (or models done for the day): the job should come back later, not use an attempt
            raise GeminiError(TEMPORARY, "no Gemini model answered (temporary): " + ", ".join(failures))
        raise GeminiError("all_models_failed", "no Gemini model answered: " + ", ".join(failures))

    def _observe(self, model, messages, temperature, max_tokens, json_mode, status, outcome, ms, raw: bytes | None = None,
                 quota: str = "", retry_after: float | None = None):
        """Hand one request to the observer (the AI call log). Never fails the call."""
        if not self._observer:
            return
        try:
            self._observer({"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens,
                            "json_mode": json_mode, "status": status, "outcome": outcome, "duration_ms": ms,
                            "raw": raw, "quota": quota, "retry_after": retry_after})
        except Exception:                                      # the log must never break an analysis
            pass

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
