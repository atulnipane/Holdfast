"""NSE end-of-day bhavcopy (UDiFF format): daily OHLC for every listed security, keyed by ISIN."""
from __future__ import annotations

import csv
import io
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, timedelta

URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{d}_F_0000.csv.zip"
EQUITY_SERIES = {"EQ", "BE", "BZ", "SM", "ST", "IV", "RR"}
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


class BhavcopyMissing(Exception):
    """No file for that date (weekend, holiday, or not published yet)."""


def parse(zip_bytes: bytes) -> list[dict]:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        text = z.read(name).decode("utf-8-sig")
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        if r.get("SctySrs") not in EQUITY_SERIES or not r.get("ISIN"):
            continue
        try:
            vol = r.get("TtlTradgVol") or ""
            rows.append({"date": r["TradDt"][:10], "isin": r["ISIN"], "symbol": r["TckrSymb"], "series": r["SctySrs"],
                         "open": float(r["OpnPric"]), "high": float(r["HghPric"]), "low": float(r["LwPric"]),
                         "close": float(r["ClsPric"]), "volume": int(float(vol)) if vol else None})
        except (KeyError, ValueError):
            continue
    return rows


def download(d: date, timeout: int = 30) -> list[dict]:
    req = urllib.request.Request(URL.format(d=d.strftime("%Y%m%d")), headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return parse(r.read())
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            raise BhavcopyMissing(f"{d}: HTTP {e.code}") from None
        raise


def trading_days(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def fetch_range(start: date, end: date, have: set[str], pause: float = 0.6, log=print, on_day=None) -> list[dict]:
    """Download every weekday in the range not already stored. Missing days are skipped quietly.
    With `on_day`, each day's rows are handed over (and can be saved) as soon as they arrive,
    so an interruption loses at most one day; the return value is then empty."""
    out = []
    for d in trading_days(start, end):
        if d.isoformat() in have:
            continue
        try:
            rows = download(d)
            if on_day:
                on_day(d, rows)
            else:
                out += rows
            log(f"{d}: {len(rows)} securities")
        except BhavcopyMissing:
            pass
        except Exception as e:  # network trouble: report and continue
            log(f"{d}: failed ({e})")
        time.sleep(pause)
    return out


def fetch_days(days: list[date], pause: float = 0.6, log=print, on_day=None) -> None:
    """Download exactly these days (used to refill history). A day that fails is reported and left as it was."""
    for d in days:
        try:
            rows = download(d)
            on_day(d, rows)
        except BhavcopyMissing as e:
            log(f"{d}: not available ({e})")
        except Exception as e:
            log(f"{d}: failed ({e}), kept the existing rows")
        time.sleep(pause)
