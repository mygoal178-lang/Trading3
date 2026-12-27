from fastapi import APIRouter, HTTPException, Query

from ..config import settings
from ..core.exceptions import MarketDataError
from ..market_data import market_data_service
from ..market_data.binance_public import binance_public, to_binance_symbol

router = APIRouter(prefix="/api/market", tags=["market"])


@router.get("/assets")
async def get_assets():
    # On-demand refresh for serverless (no background worker on Vercel)
    snap = await market_data_service.snapshot()
    if snap["count"] == 0 or snap.get("stale"):
        try:
            await market_data_service.refresh()
            snap = await market_data_service.snapshot()
        except MarketDataError as exc:
            if snap["count"] == 0:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            snap = await market_data_service.snapshot()
    return snap


@router.get("/assets/{coin_id}")
async def get_asset(coin_id: str):
    snapshot = await market_data_service.snapshot()
    for asset in snapshot["assets"]:
        if asset["id"] == coin_id or asset.get("symbol") == coin_id.upper():
            return asset
    raise HTTPException(status_code=404, detail="Asset not found")


@router.get("/overview")
async def market_overview():
    snap = await market_data_service.snapshot()
    assets = snap["assets"]
    gainers = sum(1 for a in assets if (a.get("change_24h_pct") or 0) > 0)
    losers = sum(1 for a in assets if (a.get("change_24h_pct") or 0) < 0)
    total_mcap = sum(a.get("market_cap_usd") or 0 for a in assets)
    total_vol = sum(a.get("volume_24h_usd") or 0 for a in assets)
    avg_change = (
        sum((a.get("change_24h_pct") or 0) for a in assets) / len(assets) if assets else 0
    )
    breadth = "neutral"
    if assets:
        ratio = gainers / max(len(assets), 1)
        if ratio >= 0.6:
            breadth = "risk_on"
        elif ratio <= 0.4:
            breadth = "risk_off"
    return {
        "count": snap["count"],
        "status": snap["status"],
        "updated_at": snap["updated_at"],
        "gainers": gainers,
        "losers": losers,
        "avg_change_24h_pct": round(avg_change, 3),
        "breadth": breadth,
        "total_market_cap_usd": total_mcap,
        "total_volume_24h_usd": total_vol,
        "stale": snap.get("stale", False),
        "error": snap.get("error"),
    }


@router.get("/candles")
async def get_candles(
    symbol: str = Query(...),
    interval: str = Query("1h"),
    limit: int = Query(200, ge=1, le=1000),
):
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    try:
        candles = await binance_public.get_klines(symbol, interval=interval, limit=limit)
        return {
            "symbol": to_binance_symbol(symbol),
            "interval": interval,
            "count": len(candles),
            "candles": candles,
            "provider": "binance_public",
            "trading": False,
        }
    except MarketDataError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/candles/multi")
async def get_candles_multi(
    symbol: str = Query(...),
    intervals: str = Query("15m,1h,4h,1d", description="Comma-separated Binance intervals"),
    limit: int = Query(100, ge=10, le=500),
):
    """Fetch several timeframes at once for multi-TF research."""
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    out = {}
    errors = {}
    for part in intervals.split(","):
        iv = part.strip()
        if not iv:
            continue
        try:
            candles = await binance_public.get_klines(symbol, interval=iv, limit=limit)
            closes = [c["close"] for c in candles]
            out[iv] = {
                "count": len(candles),
                "last_close": closes[-1] if closes else None,
                "change_pct": (
                    round((closes[-1] / closes[0] - 1) * 100, 3) if len(closes) > 1 and closes[0] else None
                ),
                "candles": candles,
            }
        except Exception as exc:
            errors[iv] = str(exc)
    return {
        "symbol": to_binance_symbol(symbol),
        "timeframes": out,
        "errors": errors or None,
        "provider": "binance_public",
        "trading": False,
    }


@router.get("/depth")
async def get_depth(symbol: str = Query(...), limit: int = Query(20)):
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    try:
        return await binance_public.get_depth(symbol, limit=limit)
    except MarketDataError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/ticker")
async def get_ticker(symbol: str = Query(...)):
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    try:
        return await binance_public.get_ticker_24h(symbol)
    except MarketDataError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/exchange-info")
async def exchange_info(symbol: str = Query(..., description="e.g. BTC or BTCUSDT")):
    """Public symbol filters (tick/step/min notional) to help manual order sizing."""
    if not settings.binance_enabled:
        raise HTTPException(status_code=503, detail="Binance public adapter disabled")
    try:
        pair = to_binance_symbol(symbol)
        data = await binance_public._get("/api/v3/exchangeInfo", {"symbol": pair})
        symbols = data.get("symbols") or []
        if not symbols:
            raise HTTPException(status_code=404, detail="Symbol not found on Binance spot")
        info = symbols[0]
        filters = {f["filterType"]: f for f in info.get("filters") or []}
        price_filter = filters.get("PRICE_FILTER", {})
        lot_filter = filters.get("LOT_SIZE", {})
        notional = filters.get("NOTIONAL") or filters.get("MIN_NOTIONAL") or {}
        return {
            "symbol": info.get("symbol"),
            "status": info.get("status"),
            "base_asset": info.get("baseAsset"),
            "quote_asset": info.get("quoteAsset"),
            "tick_size": price_filter.get("tickSize"),
            "step_size": lot_filter.get("stepSize"),
            "min_qty": lot_filter.get("minQty"),
            "min_notional": notional.get("minNotional"),
            "provider": "binance_public",
            "trading": False,
            "note": "Use these filters when placing manual orders on Binance. GrokTrade does not place orders.",
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
