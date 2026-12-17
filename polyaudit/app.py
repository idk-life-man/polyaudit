from __future__ import annotations

import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse

from . import data
import logging

from .metrics import is_open, track_record
from .sizing import sizing_check

STATIC = Path(__file__).resolve().parent.parent / "static"
CACHE_TTL = 600
_cache: dict[str, tuple[float, dict]] = {}

app = FastAPI(title="polyaudit", docs_url=None, redoc_url=None)


def load_wallet(wallet: str) -> dict:
    hit = _cache.get(wallet)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    positions, partial = data.fetch_all_positions(wallet)
    curve = data.fetch_pnl_curve(wallet)
    out = {"positions": positions, "partial": partial, "curve": curve, "fetched_at": int(time.time())}
    _cache[wallet] = (time.time(), out)
    if len(_cache) > 500:  # keep memory bounded
        for k, _ in sorted(_cache.items(), key=lambda kv: kv[1][0])[:100]:
            _cache.pop(k, None)
    return out


@app.get("/api/audit")
def audit(q: str = Query(..., max_length=200), cash: float | None = Query(None, ge=0, le=1e9)):
    try:
        wallet, name = data.resolve_wallet(q)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(502, "Couldn't reach Polymarket's profile search. Try the wallet address.")
    try:
        w = load_wallet(wallet)
    except Exception:
        logging.exception("data api failed for %s", wallet)
        raise HTTPException(502, "Couldn't reach Polymarket's data API. Try again in a minute.")
    rec = track_record(w["positions"], w["curve"], w["partial"]).to_dict()
    out = {"wallet": wallet, "name": name, "fetched_at": w["fetched_at"], "record": rec}
    if cash is not None:
        open_pos = [p for p in w["positions"] if is_open(p)]
        slugs = {p["event_slug"] for p in open_pos if p.get("negative_risk") and p.get("event_slug")}
        try:
            out["sizing"] = sizing_check(open_pos, data.fetch_events(slugs), cash)
        except Exception as e:  # sizing is optional; never break the audit
            out["sizing"] = {"ok": False, "reason": f"Sizing check failed: {type(e).__name__}"}
    return JSONResponse(out, headers={"Cache-Control": "public, max-age=60"})


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


def main():
    import uvicorn
    uvicorn.run("polyaudit.app:app", host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
