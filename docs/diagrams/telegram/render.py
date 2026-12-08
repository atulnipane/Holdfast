"""Render docs/diagrams/telegram/messages/*.html as Telegram-style dark chat screenshots, 400 px wide at 2x.

    python3 docs/diagrams/telegram/render.py          (from the repository root; needs Google Chrome)

Writes images/telegram-examples/<name>.png. Headless Chrome runs twice per message: the first pass measures the page
height, the second takes the screenshot at exactly that height. The page wrapper is built in a temporary folder.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

CHROME = {"darwin": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}.get(sys.platform, "google-chrome")
HERE = Path(__file__).resolve().parent
MSG, OUT = HERE / "messages", HERE.parents[2] / "images" / "telegram-examples"
OUT.mkdir(parents=True, exist_ok=True)
WIDTH = 400
ITEMS = [("stop_check", "4:15 PM"), ("morning_brief", "8:50 AM"), ("weekly_synthesis", "5:22 PM")]

CSS = """
:root { --bg:#0e1621; --bar:#17212b; --bubble:#182533; --text:#f5f5f5; --muted:#7f91a4; --link:#6ab3f3; --code:#e5a56b; }
* { box-sizing:border-box; margin:0; padding:0; }
html, body { background:var(--bg); width:%dpx; }
body { font:15px/1.38 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color:var(--text);
       -webkit-font-smoothing:antialiased; }
.bar { display:flex; align-items:center; gap:12px; padding:10px 14px; background:var(--bar); }
.back { color:var(--muted); font-size:20px; width:16px; }
.avatar { width:38px; height:38px; border-radius:50%%; background:linear-gradient(135deg,#3a6ea5,#6a4fb3);
          display:flex; align-items:center; justify-content:center; font-weight:700; font-size:17px; color:#fff; }
.name { font-weight:600; font-size:16px; } .sub { color:var(--muted); font-size:13px; }
.chat { padding:12px 10px 14px; }
.bubble { background:var(--bubble); border-radius:12px 12px 12px 4px; padding:8px 11px 6px; white-space:pre-wrap;
          overflow-wrap:anywhere; max-width:372px; }
.bubble + .bubble { margin-top:6px; }
.time { text-align:right; color:var(--muted); font-size:11.5px; margin-top:2px; }
b { font-weight:600; } a, .cmd { color:var(--link); text-decoration:none; }
code { font:13.5px/1.3 ui-monospace, Menlo, monospace; color:var(--code); }
"""


def tg(html: str) -> str:
    """Telegram makes /commands clickable: colour them, outside tags and <code>."""
    parts = re.split(r"(<code>.*?</code>|<[^>]+>)", html)
    return "".join(p if p.startswith("<") else
                   re.sub(r"(?<![\w/])(/[a-z][A-Za-z0-9_]*)", r'<span class="cmd">\1</span>', p) for p in parts)


def page(body: str, when: str) -> str:
    bubbles = "".join(f'<div class="bubble">{tg(m)}<div class="time">{when}</div></div>'
                      for m in body.split("\n\n---- next message ----\n\n"))
    return (f'<!doctype html><html><head><meta charset="utf-8"><style>{CSS % WIDTH}</style></head>'
            f'<body><div class="bar"><span class="back">&#8592;</span><div class="avatar">H</div>'
            f'<div><div class="name">Holdfast</div><div class="sub">bot</div></div></div>'
            f'<div class="chat">{bubbles}</div>'
            f'<script>document.body.dataset.h = Math.ceil(document.body.getBoundingClientRect().height)</script>'
            f'</body></html>')


def chrome(*args):
    return subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", *args],
                          capture_output=True, text=True, timeout=60)


with tempfile.TemporaryDirectory() as tmp:
    for name, when in ITEMS:
        html = Path(tmp) / f"{name}.html"
        html.write_text(page((MSG / f"{name}.html").read_text(), when))
        h = int(re.search(r'data-h="(\d+)"', chrome(f"--window-size={WIDTH},200", "--dump-dom", html.as_uri()).stdout).group(1))
        png = OUT / f"{name.replace('_', '-')}.png"
        chrome(f"--window-size={WIDTH},{h}", "--force-device-scale-factor=2", f"--screenshot={png}", html.as_uri())
        print(png.relative_to(HERE.parents[2]), f"{WIDTH * 2}x{h * 2}")
