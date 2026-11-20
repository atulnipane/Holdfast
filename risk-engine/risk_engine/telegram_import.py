"""Import a Telegram Desktop chat export (HTML or JSON) into the journal's message log.

Telegram Desktop → the bot chat → ⋮ → Export chat history (HTML or JSON; no media needed).
Messages keep their Telegram IDs, so importing twice, or after live logging started, adds nothing twice.
"""
from __future__ import annotations

import html as htmllib
import json
import re
from datetime import datetime
from pathlib import Path

SKIP_KINDS = {"login", "ack", "help", "usage"}    # decisions 6A-1 and O-3: neither logged live nor imported

# (opening pattern, kind, workflow): matched against the first line of a bot message, in order
KINDS = [
    (r"^⚠️? ?kite alerts", "alert", "intraday_monitor"),
    (r"^🗓️? ?multi-day drop alert", "multiday_alert", "eod_report"),
    (r"^🔍 ?alert check", "alert_check", "telegram_commands"),
    (r"^📊 ?eod report", "eod", "eod_report"),
    (r"^⚠️? ?eod report skipped", "eod_skip", "eod_report"),
    (r"^💼 ?holdings digest", "digest_holdings", "stock_research"),
    (r"^👀 ?watchlist digest", "digest_watchlist", "stock_research"),
    (r"^📰 ?stock news", "news", "stock_research"),
    (r"^📰 ?fetching news", "ack", "telegram_commands"),
    (r"^🔎 ?[A-Z0-9&-]+ \(", "research", "stock_research"),
    (r"^📈 ?portfolio snapshot", "portfolio", "telegram_commands"),
    (r"^👀 ?watchlist ·", "watchlist", "telegram_commands"),
    (r"^👀 ?fetching", "ack", "telegram_commands"),
    (r"^(✅ ?removed .* from your watchlist|👀 ?added .* to your watchlist|👀 .* already on your watchlist)", "watch", "telegram_commands"),
    (r"^🛡️? ?stop check|^⚠️ ?stop check", "stop_check", "stop_check"),
    (r"^🗓️? ?weekly review", "review", "risk_engine"),
    (r"^🌅 ?morning brief", "morning_brief", "risk_engine"),
    (r"^⚖️? ?risk", "risk", "risk_engine"),
    (r"^📐", "size", "risk_engine"),
    (r"^🎯", "stop_set", "risk_engine"),
    (r"^(✅ ?logged in to kite|❌ ?kite login|🌅 ?good morning|⏰ ?reminder|🔑 ?kite login|🔒 ?you haven.t logged in)",
     "login", "login"),
    (r"^🤖 ?kite monitor", "help", "telegram_commands"),
    (r"^usage:", "usage", "telegram_commands"),
]


def classify(text: str) -> tuple[str, str]:
    first = (text or "").strip().split("\n", 1)[0].strip().lower()
    for pat, kind, wf in KINDS:
        if re.search(pat, first, re.I):
            return kind, wf
    return "other", ""


def find_symbols(text: str, known: set[str]) -> list[str]:
    """Known stock symbols mentioned in a message. 'ETERNAL-BE' also counts as 'ETERNAL'."""
    found = set()
    for tok in re.findall(r"\b[A-Z][A-Z0-9&]{1,19}(?:-[A-Z]{2})?\b", text or ""):
        base = tok.split("-")[0]
        if tok in known:
            found.add(tok)
        if base in known:
            found.add(base)
    return sorted(found)


# ---------------- parsing ----------------

_LINK = re.compile(r'<a\s[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.S | re.I)


def link_text(heading: str, url: str) -> str:
    """How a link reads in stored plain text: 'heading (address)', or just the address when they are the same."""
    heading, url = heading.strip(), url.strip()
    return url if not heading or heading == url else f"{heading} ({url})"


def links_of(fragment: str) -> list[dict]:
    """Every link in a piece of Telegram HTML: [{heading, url}], in order."""
    out = []
    for url, inner in _LINK.findall(fragment or ""):
        heading = htmllib.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        out.append({"heading": heading, "url": htmllib.unescape(url)})
    return out


def _clean(fragment: str) -> str:
    """Telegram HTML to stored plain text. Links keep both their heading and their address (decision 6A-3)."""
    t = re.sub(r"<br\s*/?>", "\n", fragment or "")
    # decode the heading and address before comparing them, then re-encode, so the final unescape runs exactly once
    t = _LINK.sub(lambda m: htmllib.escape(link_text(htmllib.unescape(re.sub(r"<[^>]+>", "", m.group(2))),
                                                     htmllib.unescape(m.group(1))), quote=False), t)
    t = re.sub(r"<[^>]+>", "", t)
    return htmllib.unescape(t).strip()


def _html_date(s: str) -> str | None:
    s = re.sub(r"\s*UTC[+-]\d{2}:\d{2}$", "", s.strip())
    for fmt in ("%d %B %Y, %H:%M:%S", "%d.%m.%Y %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).isoformat(timespec="seconds")
        except ValueError:
            continue
    return None


def parse_html(text: str) -> list[dict]:
    out, sender = [], None
    for block in re.split(r'(?=<div class="message (?:default|service))', text)[1:]:
        m = re.match(r'<div class="message (default|service)([^"]*)" id="message(-?\d+)"', block)
        if not m or m.group(1) != "default":
            continue
        fn = re.search(r'<div class="from_name">\s*(.*?)\s*</div>', block, re.S)
        if fn:
            sender = _clean(fn.group(1))
        d = re.search(r'class="pull_right date details" title="([^"]+)"', block)
        tx = re.search(r'<div class="text">(.*?)</div>\s*(?:<div class="(?:reply_markup|signature)|</div>)', block, re.S)
        raw = tx.group(1).strip() if tx else ""
        body = _clean(raw)
        if body:
            out.append({"id": m.group(3), "date": _html_date(d.group(1)) if d else None, "sender": sender, "text": body,
                        "html": raw if "<a " in raw.lower() else None})
    return out


def parse_json(data: dict) -> list[dict]:
    out = []
    for m in data.get("messages", []):
        if m.get("type") != "message":
            continue
        t, html_parts, has_link = m.get("text"), [], False
        if isinstance(t, list):
            plain = []
            for x in t:
                if isinstance(x, str):
                    plain.append(x); html_parts.append(htmllib.escape(x, quote=False))
                    continue
                txt, typ = x.get("text", ""), x.get("type")
                url = x.get("href") if typ == "text_link" else (txt if typ == "link" else None)
                if url:
                    has_link = True
                    plain.append(link_text(txt, url))
                    html_parts.append(f'<a href="{htmllib.escape(url)}">{htmllib.escape(txt, quote=False)}</a>')
                else:
                    plain.append(txt); html_parts.append(htmllib.escape(txt, quote=False))
            t = "".join(plain)
        if t:
            out.append({"id": str(m.get("id")), "date": (m.get("date") or "")[:19] or None,
                        "sender": m.get("from"), "text": t.strip(), "html": "".join(html_parts) if has_link else None})
    return out


def load_export(path: str | Path) -> list[dict]:
    p = Path(path)
    if p.is_dir():
        files = sorted(p.glob("result.json")) or sorted(p.glob("messages*.html"))
        rows = []
        for f in files:
            rows += load_export(f)
        return rows
    if p.suffix.lower() == ".json":
        return parse_json(json.loads(p.read_text(encoding="utf-8")))
    return parse_html(p.read_text(encoding="utf-8"))


def bot_sender(rows: list[dict]) -> str | None:
    """The bot is the sender whose messages are not commands (yours start with '/')."""
    counts: dict[str, list[int]] = {}
    for r in rows:
        c = counts.setdefault(r["sender"] or "", [0, 0])
        c[0 if r["text"].startswith("/") else 1] += 1
    scored = sorted(counts.items(), key=lambda kv: (kv[1][1] - kv[1][0]) / max(1, sum(kv[1])), reverse=True)
    return scored[0][0] if scored else None


def import_export(journal, path: str | Path, known_symbols: set[str]) -> dict:
    """Import an export file or a whole export folder. Messages dated at or after the first live-logged message are
    skipped (decision 6A-15): live logging already holds them, and their identifiers differ, so they would double."""
    rows = load_export(path)
    bot = bot_sender(rows)
    first_live = journal.db.execute("SELECT MIN(sent_at) m FROM messages WHERE source='live'").fetchone()["m"]
    added, kinds, overlap, skipped_kinds = 0, {}, 0, {}
    for r in rows:
        if first_live and r["date"] and r["date"] >= first_live:
            overlap += 1
            continue
        if r["sender"] == bot:
            kind, wf = classify(r["text"])
            if kind in SKIP_KINDS:
                skipped_kinds[kind] = skipped_kinds.get(kind, 0) + 1
                continue
        else:
            kind, wf = ("command" if r["text"].startswith("/") else "you"), "you"
        mid = journal.add_message(r["text"], r["date"], wf, kind, find_symbols(r["text"], known_symbols),
                                  telegram_id=r["id"], source="import", html=r.get("html"))
        if mid:
            added += 1
            kinds[kind] = kinds.get(kind, 0) + 1
    dates = [r["date"] for r in rows if r["date"]]
    n_kinds = sum(skipped_kinds.values())
    return {"read": len(rows), "added": added, "skipped": len(rows) - added - overlap - n_kinds, "skipped_overlap": overlap,
            "skipped_kinds": skipped_kinds,
            "first_live": first_live, "bot": bot,
            "from": min(dates) if dates else None, "to": max(dates) if dates else None, "kinds": kinds}
