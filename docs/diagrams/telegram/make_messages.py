"""The three Telegram examples in the README, built with Holdfast's own message code (no Kite, NSE or Gemini calls).

    python docs/diagrams/telegram/make_messages.py                 (from the repository root, risk-engine's packages installed)
    python3 docs/diagrams/telegram/render.py                       (then: the PNGs in images/telegram-examples/)

Writes docs/diagrams/telegram/messages/*.html: the exact Telegram HTML the engine produces for
- the stop check (4:15 PM): `gtt_advice()` and `telegram_message()`;
- the Morning Brief (8:50 AM): `morning_brief()` end to end, on in-memory databases;
- the weekly synthesis: `digest()` on stored analyses.

What is real and what is not: the stock names, stop and trigger prices, the quarterly results and the AI text are as
Holdfast produced them. Quantities, the trades under "Your reasons" and the heat figure are made up. The week's price
comparison is set here rather than computed from price history. ISINs are placeholders and are not shown.
"""
import sys
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "risk-engine"))
OUT = Path(__file__).resolve().parent / "messages"
OUT.mkdir(exist_ok=True)

from risk_engine import ai, capture, delivery, sector, synthesis      # noqa: E402
from risk_engine.filings import RESULT_COLS                            # noqa: E402
from risk_engine.journal import Journal                                # noqa: E402
from risk_engine.live import gtt_advice                                # noqa: E402
from risk_engine.models import Settings, Trade                         # noqa: E402
from risk_engine.store import Store                                    # noqa: E402
from risk_engine.sync import telegram_message                          # noqa: E402


def holding(st, sym, isin, day, n):
    st.set_isin(sym, isin)
    st.add_trades([Trade(symbol=sym, isin=isin, trade_date=day, side="buy", qty=100, price=100.0, trade_id=f"B{n}",
                         order_id=f"O{n}", exec_time=datetime(day.year, day.month, day.day, 10), seq=n)])


# ---------------- Stop check, Mon 23 Nov 2026, 4:15 PM ----------------
s = Settings()


def view(sym, qty, thesis, disaster):
    return SimpleNamespace(symbol=sym, qty=qty, final=thesis, r1=round(thesis - disaster, 2))   # 1R = thesis - disaster


def gtt(trigger, qty):
    return {"stop_trigger": trigger, "sell_qty": qty}


cases = [   # (position: quantity, thesis stop, disaster level), the GTTs in the account
    (view("BSE", 450, 3573.00, 3074.60), [gtt(3573.00, 450)]),                # GTT at the thesis stop: move it 1R lower
    (view("CUPID", 6000, 311.25, 251.35), [gtt(311.25, 2000)] * 3),           # three GTTs, one per buy: merge them
    (view("KABRAEXTRU", 5000, 663.48, 550.45), [gtt(607.55, 3500)]),          # bought more: quantity and trigger change
    (view("KALYANKJIL", 2400, 604.20, 500.10), [gtt(604.20, 2400)]),
]
positions = []
for v, g in cases:
    action, text = gtt_advice(v, g, s)
    positions.append({"symbol": v.symbol, "qty": v.qty, "action": action, "advice": text})

orders = [{"ref": "T31", "side": "buy", "symbol": "KABRAEXTRU", "qty": 1500, "price": 612.40, "first_date": date(2026, 11, 20), "fills": 3},
          {"ref": "T30", "side": "buy", "symbol": "CUPID", "qty": 2000, "price": 358.75, "first_date": date(2026, 11, 19), "fills": 2}]
why = [f"• {o['ref']} · {capture.describe(o)}: reply <code>/reason {o['ref']} your reason</code>" for o in orders]  # as reason_prompts()

summary = {"positions": positions, "sell_today": [], "new_buys": [], "review": None, "filings_lines": [],
           "why_prompts": why, "heat": {"pct": 0.0284, "cap": s.heat_cap}, "issues": []}
(OUT / "stop_check.html").write_text(telegram_message(summary, date(2026, 11, 23), s))

# ---------------- Morning Brief, Mon 23 Nov 2026, 8:50 AM ----------------
RESULTS = {   # symbol: ((revenue, net profit, EPS) quarter to 30 Sep 2026, (revenue, net profit) a year earlier), rupees
    "BSE": ((14326600000.0, 8075200000.0, 19.64), (10683900000.0, 5570200000.0)),
    "CUPID": ((1878619000.0, 562244000.0, 0.42), (844468000.0, 241298000.0)),
    "KABRAEXTRU": ((2209619000.0, 39693000.0, 1.13), (1346017000.0, 3319000.0)),
    "KALYANKJIL": ((103226160000.0, 4270950000.0, 4.14), (78560260000.0, 2605100000.0)),
    "LAURUSLABS": ((22063700000.0, 4361900000.0, 8.17), (16534700000.0, 1944900000.0)),
}
st, j = Store(":memory:"), Journal(":memory:")
rows = []
for i, (sym, (now, ago)) in enumerate(RESULTS.items()):
    holding(st, sym, f"INE00{i}X01011", date(2026, 9, 1 + i), i)
    base = {c: None for c in RESULT_COLS}
    rows += [{**base, "symbol": sym, "period_end": "2025-09-30", "basis": "consolidated", "revenue": ago[0],
              "net_profit": ago[1], "filed_at": "2025-11-10T18:00:00", "source": "xbrl"},
             {**base, "symbol": sym, "period_end": "2026-09-30", "basis": "consolidated", "revenue": now[0],
              "net_profit": now[1], "eps": now[2], "filed_at": "2026-11-10T18:00:00", "source": "xbrl"}]
j.upsert("results", rows)
j.mark_results_notified([(sym, "2025-09-30", "consolidated") for sym in RESULTS])   # last year's: announced long ago
(OUT / "morning_brief.html").write_text(delivery.morning_brief(st, j, date(2026, 11, 23)))

# ---------------- Weekly synthesis, 28 Nov - 4 Dec 2026 ----------------
END = "2026-12-04"
st, j = Store(":memory:"), Journal(":memory:")
ai.ensure(j)
for i, sym in enumerate(("LAURUSLABS", "MCX")):
    holding(st, sym, f"INE00{i}Y01011", date(2026, 7, 1 + i), i)
j.add_snapshots([{"date": END, "isin": f"INE00{i}Y01011", "symbol": k, "qty": 1, "avg": 1, "price": 1, "current_r": r,
                  "thesis": 1, "thesis_source": "", "gtt_triggers": "[]", "breakeven_status": "", "risk_pct": 0,
                  "heat_pct": 0} for i, (k, r) in enumerate({"LAURUSLABS": 1.74, "MCX": 0.47}.items())])
WEEK = {"LAURUSLABS": (0.035, "Nifty Midcap 50", 0.002), "MCX": (0.054, None, None)}     # stock, sector index, sector
sector.compare = lambda store, journal, sym, isin, start, end: {
    "stock": WEEK[sym][0], "nifty": 0.004, "sector_name": WEEK[sym][1], "sector": WEEK[sym][2]}

SYN = [   # (symbol, analysis number shown as /full_A..., the AI's points, what to watch)
    ("LAURUSLABS", 127,
     ["No new corporate filings, quarterly results, or ownership changes were announced during the week."],
     "Commissioning of Laurus Bio LB-4 fermentation facility scheduled for Q3 FY27."),
    ("MCX", 143,
     ["Morgan Stanley hiked target price by 10%, citing strong November turnover and raising FY27-29 profit estimates.",
      "Market capitalisation crossed the landmark ₹1 lakh crore mark amid sustained trading momentum in commodities.",
      "Stock gained 5.44% this week to ₹4,066.10, outperforming the Nifty 50's 0.36% rise."],
     "Sustenance of average daily turnover momentum across key commodity contracts and broader precious metal trading volumes."),
]
for sym, n, lines, watch in SYN:
    j.db.execute("INSERT INTO analyses (id, seq, kind, symbol, period, created_at, title) VALUES (?,?,?,?,?,?,?)",
                 (f"X{n - 1}", n - 1, "placeholder", "-", END, "2026-12-05T00:00:00", "-"))   # so the next id is A{n}
    assert j.add_analysis("synthesis", sym, f"{sym} week", "", {"watch": watch}, "\n".join(lines), period=END) == f"A{n}"
d = synthesis.digest(st, j, [x[0] for x in SYN], [END])
(OUT / "weekly_synthesis.html").write_text("\n\n---- next message ----\n\n".join(d["messages"]))

for f in sorted(OUT.glob("*.html")):
    print(f"==== {f.name}\n{f.read_text()}\n")
