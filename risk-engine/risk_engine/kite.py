"""Minimal read-only Kite Connect client (standard library only)."""
from __future__ import annotations

import json
import urllib.error
import urllib.request


class KiteError(Exception):
    pass


class KiteClient:
    BASE = "https://api.kite.trade"

    def __init__(self, api_key: str, access_token: str, base: str | None = None, timeout: int = 20):
        if not api_key or not access_token:
            raise KiteError("Missing Kite API key or today's access token.")
        self.api_key, self.token, self.base, self.timeout = api_key, access_token, base or self.BASE, timeout

    def _get(self, path: str):
        req = urllib.request.Request(self.base + path, headers={
            "X-Kite-Version": "3", "Authorization": f"token {self.api_key}:{self.token}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode()).get("message", str(e))
            except Exception:
                msg = str(e)
            raise KiteError(f"{path}: {e.code} {msg}") from None
        except urllib.error.URLError as e:
            raise KiteError(f"{path}: {e.reason}") from None
        if body.get("status") != "success":
            raise KiteError(f"{path}: {body.get('message', 'unexpected response')}")
        return body.get("data")

    def profile(self):
        return self._get("/user/profile")

    def holdings(self) -> list[dict]:
        return self._get("/portfolio/holdings") or []

    def positions(self) -> dict:
        return self._get("/portfolio/positions") or {}

    def trades(self) -> list[dict]:
        """Today's executed trades only (Kite keeps no history in this API)."""
        return self._get("/trades") or []

    def gtts(self) -> list[dict]:
        return self._get("/gtt/triggers") or []
