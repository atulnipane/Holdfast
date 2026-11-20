"""Stage 6C: the AI work queue on Gemini's free tier.

Decisions (docs/decisions-stage-6-7.md):
- Q17 priority: 1 results analysis, 2 material-filing summaries, 3 new management views, 4 story checks, 5 back-fill.
  Work stopped by the daily limit resumes the next day automatically, until everything is done.
- R8: Flash for heavy reading (results analysis, management view, story check, reading results from a PDF);
  Flash-Lite for one-line summaries. C3: the model chains and limits come from settings.
- R9: when every Flash model has used its daily requests, heavy jobs wait for the next day (no drop to Flash-Lite).

Usage is counted per model per day (Indian date). Calls to one model are spaced to respect its per-minute limit.
A model that answers 401/403/404 or a quota error is marked used up for the day. Nothing here logs the key.
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Callable

from .capture import now_ist
from .gemini import GeminiClient, GeminiError
from .journal import Journal

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_jobs (
  id INTEGER PRIMARY KEY, kind TEXT, symbol TEXT, ref TEXT, priority INTEGER, model_class TEXT, status TEXT,
  attempts INTEGER DEFAULT 0, last_error TEXT, payload TEXT, created_at TEXT, updated_at TEXT, result TEXT,
  reported INTEGER DEFAULT 0, UNIQUE (kind, symbol, ref)
);
CREATE TABLE IF NOT EXISTS ai_usage (
  day TEXT, model TEXT, requests INTEGER DEFAULT 0, used_up INTEGER DEFAULT 0, note TEXT, PRIMARY KEY (day, model)
);
CREATE TABLE IF NOT EXISTS promises (
  id INTEGER PRIMARY KEY, symbol TEXT, quarter TEXT, metric TEXT, target TEXT, horizon TEXT, quote TEXT, page INTEGER,
  status TEXT DEFAULT 'open', status_note TEXT, analysis_id TEXT, checked_by TEXT, updated_at TEXT,
  UNIQUE (symbol, quarter, metric, target)
);
"""

PRIORITY = {"results_analysis": 1, "results_from_pdf": 1, "filing_summary": 2, "mgmt_view": 3, "story_check": 4,
            "mgmt_backfill": 5}
MODEL_CLASS = {"filing_summary": "lite"}            # everything else is heavy reading: Flash


def ensure(journal: Journal):
    journal.db.executescript(SCHEMA)


def today_ist() -> str:
    return now_ist().date().isoformat()


# ---------------- the queue ----------------

def enqueue(journal: Journal, kind: str, symbol: str, ref: str, payload: dict | None = None,
            priority: int | None = None) -> bool:
    """Add a job once (kind + symbol + ref is unique). Returns False if it was already queued or done."""
    ensure(journal)
    pr = priority or (5 if kind == "mgmt_view" and (payload or {}).get("backfill") else PRIORITY[kind])
    cur = journal.db.execute(
        "INSERT OR IGNORE INTO ai_jobs (kind, symbol, ref, priority, model_class, status, payload, created_at, updated_at) "
        "VALUES (?,?,?,?,?,'queued',?,?,?)",
        (kind, symbol, ref, pr, MODEL_CLASS.get(kind, "flash"), json.dumps(payload or {}, default=str),
         now_ist().isoformat(timespec="seconds"), now_ist().isoformat(timespec="seconds")))
    journal.db.commit()
    return cur.rowcount == 1


def queued(journal: Journal) -> list[dict]:
    ensure(journal)
    return [dict(r) for r in journal.db.execute(
        "SELECT * FROM ai_jobs WHERE status='queued' ORDER BY priority, id")]


def status(journal: Journal, settings) -> dict:
    ensure(journal)
    counts = {f"{r['kind']}:{r['status']}": r["n"] for r in journal.db.execute(
        "SELECT kind, status, COUNT(*) n FROM ai_jobs GROUP BY kind, status")}
    day = today_ist()
    usage = {r["model"]: {"requests": r["requests"], "used_up": bool(r["used_up"]), "note": r["note"]}
             for r in journal.db.execute("SELECT * FROM ai_usage WHERE day=?", (day,))}
    left = {m: max(0, settings.ai_limits.get(m, [0, 0])[1] - usage.get(m, {}).get("requests", 0))
            if not usage.get(m, {}).get("used_up") else 0 for m in settings.ai_flash_models + settings.ai_lite_models}
    return {"day": day, "jobs": counts, "usage_today": usage, "requests_left_today": left}


# ---------------- quota ----------------

def used(journal: Journal, model: str) -> tuple[int, bool]:
    r = journal.db.execute("SELECT requests, used_up FROM ai_usage WHERE day=? AND model=?", (today_ist(), model)).fetchone()
    return (r["requests"], bool(r["used_up"])) if r else (0, False)


def count(journal: Journal, model: str, used_up: bool = False, note: str = ""):
    journal.db.execute(
        "INSERT INTO ai_usage (day, model, requests, used_up, note) VALUES (?,?,?,?,?) ON CONFLICT(day, model) DO UPDATE "
        "SET requests=requests+excluded.requests, used_up=MAX(used_up, excluded.used_up), note=COALESCE(NULLIF(excluded.note,''), note)",
        (today_ist(), model, 0 if used_up else 1, int(used_up), note))
    journal.db.commit()


def available_model(journal: Journal, settings, model_class: str) -> str | None:
    chain = settings.ai_flash_models if model_class == "flash" else settings.ai_lite_models
    for m in chain:
        n, up = used(journal, m)
        limit = settings.ai_limits.get(m, [0, 0])[1]
        if not up and n < limit:
            return m
    return None


class Caller:
    """Calls one model at a time, counts usage, spaces calls by the model's per-minute limit, and on a quota or
    availability error marks that model used up for today and tries the next one in the chain."""

    def __init__(self, journal: Journal, settings, transport=None, sleep: Callable[[float], None] = time.sleep):
        self.j, self.s, self.transport, self.sleep = journal, settings, transport, sleep
        self.last_call: dict[str, float] = {}

    def _pace(self, model: str):
        rpm = max(1, self.s.ai_limits.get(model, [5, 0])[0])
        gap = 60.0 / rpm
        last = self.last_call.get(model)
        if last is not None:
            wait = gap - (time.monotonic() - last)
            if wait > 0:
                self.sleep(wait)
        self.last_call[model] = time.monotonic()

    def chat_json(self, model_class: str, system: str, user: str, validate=None, max_tokens: int = 16384):
        """(data, model). Raises Waiting when the class has no model left today; GeminiError for other failures."""
        while True:
            model = available_model(self.j, self.s, model_class)
            if model is None:
                raise Waiting(f"no {model_class} model has requests left today")
            self._pace(model)
            client = GeminiClient(models=(model,), transport=self.transport)
            if not client.configured:
                raise GeminiError("not_configured", "GEMINI_API_KEY is not set")
            try:
                data, used_model = client.chat_json(system, user, validate=validate, max_tokens=max_tokens)
                count(self.j, model)
                return data, used_model
            except GeminiError as e:
                reason = client.dead.get(model)
                if reason:                                    # 401/403/404/quota: this model is done for today
                    count(self.j, model, used_up=True, note=reason)
                    continue
                count(self.j, model)                          # it answered, but badly: that still used a request
                raise


class Waiting(Exception):
    """Daily limit reached for this kind of model: the job stays queued until tomorrow (R9)."""


class Deferred(Exception):
    """Not ready yet (e.g. the transcript has not been filed): stays queued without counting an attempt."""


# ---------------- the worker ----------------

def run(store, journal: Journal, handlers: dict, limit: int = 100, transport=None,
        sleep: Callable[[float], None] = time.sleep) -> dict:
    """Work through the queue in priority order. Jobs whose model class has nothing left today stay queued
    (resumed on the next run). A job failing `ai_max_attempts` times is marked failed with its last error."""
    ensure(journal)
    settings = store.settings()
    caller = Caller(journal, settings, transport, sleep)
    out = {"done": 0, "failed": 0, "waiting": 0, "errors": []}
    blocked: set[str] = set()
    for job in queued(journal)[:limit]:
        if job["model_class"] in blocked:
            out["waiting"] += 1
            continue
        handler = handlers.get(job["kind"])
        stamp = now_ist().isoformat(timespec="seconds")
        try:
            if handler is None:
                raise ValueError(f"no handler for {job['kind']}")
            result = handler(store, journal, caller, job, json.loads(job["payload"] or "{}"))
            journal.db.execute("UPDATE ai_jobs SET status='done', result=?, updated_at=?, attempts=attempts+1 WHERE id=?",
                               (json.dumps(result or {}, default=str), stamp, job["id"]))
            out["done"] += 1
        except Waiting:
            blocked.add(job["model_class"])
            out["waiting"] += 1
        except Deferred as e:
            journal.db.execute("UPDATE ai_jobs SET last_error=?, updated_at=? WHERE id=?", (f"deferred: {e}", stamp, job["id"]))
            out.setdefault("deferred", 0)
            out["deferred"] += 1
        except Exception as e:
            attempts = job["attempts"] + 1
            final = attempts >= settings.ai_max_attempts
            journal.db.execute("UPDATE ai_jobs SET status=?, attempts=?, last_error=?, updated_at=? WHERE id=?",
                               ("failed" if final else "queued", attempts, f"{type(e).__name__}: {e}"[:500], stamp, job["id"]))
            out["errors"].append({"job": job["id"], "kind": job["kind"], "symbol": job["symbol"], "error": f"{type(e).__name__}: {e}"[:200]})
            if final:
                out["failed"] += 1
        journal.db.commit()
    out["still_queued"] = len(queued(journal))
    return out


def failed_unreported(journal: Journal) -> list[dict]:
    ensure(journal)
    return [dict(r) for r in journal.db.execute("SELECT * FROM ai_jobs WHERE status='failed' AND reported=0 ORDER BY id")]


def mark_reported(journal: Journal, ids: list[int]):
    journal.db.executemany("UPDATE ai_jobs SET reported=1 WHERE id=?", [(i,) for i in ids])
    journal.db.commit()
