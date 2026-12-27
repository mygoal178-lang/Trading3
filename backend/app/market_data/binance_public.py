"""Binance PUBLIC market-data adapter.

Uses only unauthenticated endpoints:
  - GET /api/v3/klines
  - GET /api/v3/depth
  - GET /api/v3/ticker/24hr
  - GET /api/v3/exchangeInfo (optional helpers)

NEVER places orders. NEVER requires API keys.
Inspired by public patterns from https://github.com/sieblyio/binance (reference only).
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from ..config import settings
from ..core.exceptions import MarketDataError

logger = logging.getLogger("groktrade.binance")

# Spot public REST (no auth)
DEFAULT_BASE = "https://api.binance.com"

VALID_INTERVALS = {
    "1m", "3m", "5m", "15m", "30m",
    "1h", "2h", "4h", "6h", "8h", "12h",
    "1d", "3d", "1w", "1M",
}


def to_binance_symbol(symbol: str) -> str:
    """Normalize user input to Binance spot symbol (e.g. BTC -> BTCUSDT)."""
    s = (symbol or "").strip().upper().replace("-", "").replace("_", "").replace("/", "")
    if not s:
        raise MarketDataError("Empty symbol")
    if s.endswith("USDT") or s.endswith("USDC") or s.endswith("BUSD") or s.endswith("BTC") and len(s) > 3:
        # already pair-like; still allow BTCUSDT etc.
        if len(s) >= 6:
            return s
    if s in ("USDT", "USDC"):
        raise MarketDataError("Quote asset is not a base symbol")
    return f"{s}USDT"


class BinancePublicClient:
    """Read-only Binance Spot public API client."""

    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = (base_url or settings.binance_api_base or DEFAULT_BASE).rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {"Accept": "application/json", "User-Agent": "GrokTradeAI/1.0 (public-market-data)"}

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        timeout = httpx.Timeout(20.0, connect=10.0)
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(timeout=timeout, headers=self._headers()) as client:
            response = await client.get(url, params=params or {})
            if response.status_code == 429:
                raise MarketDataError("Binance rate limit (429)")
            if response.status_code == 418:
                raise MarketDataError("Binance IP ban (418) — back off")
            if response.status_code >= 400:
                detail = response.text[:300]
                raise MarketDataError(f"Binance HTTP {response.status_code}: {detail}")
            return response.json()

    async def ping(self) -> bool:
        try:
            await self._get("/api/v3/ping")
            return True
        except Exception as exc:
            logger.warning("Binance ping failed: %s", exc)
            return False

    async def get_klines(
        self,
        symbol: str,
        interval: str = "1h",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Return normalized OHLCV candles (oldest -> newest)."""
        pair = to_binance_symbol(symbol)
        if interval not in VALID_INTERVALS:
            raise MarketDataError(f"Invalid interval '{interval}'. Allowed: {sorted(VALID_INTERVALS)}")
        limit = max(1, min(int(limit), 1000))

        raw = await self._get(
            "/api/v3/klines",
            {"symbol": pair, "interval": interval, "limit": limit},
        )
        if not isinstance(raw, list):
            raise MarketDataError("Unexpected klines response")

        candles: list[dict[str, Any]] = []
        for row in raw:
            # Binance kline array layout
            candles.append({
                "open_time": int(row[0]),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": float(row[5]),
                "close_time": int(row[6]),
                "quote_volume": float(row[7]),
                "trades": int(row[8]),
            })
        return candles

    async def get_depth(self, symbol: str, limit: int = 20) -> dict[str, Any]:
        """Public order book snapshot. limit in {5,10,20,50,100,500,1000,5000}."""
        pair = to_binance_symbol(symbol)
        allowed = {5, 10, 20, 50, 100, 500, 1000, 5000}
        if limit not in allowed:
            limit = 20

        raw = await self._get("/api/v3/depth", {"symbol": pair, "limit": limit})
        bids = [[float(p), float(q)] for p, q in (raw.get("bids") or [])]
        asks = [[float(p), float(q)] for p, q in (raw.get("asks") or [])]

        best_bid = bids[0][0] if bids else None
        best_ask = asks[0][0] if asks else None
        mid = None
        spread = None
        spread_bps = None
        if best_bid is not None and best_ask is not None and best_bid > 0:
            mid = (best_bid + best_ask) / 2
            spread = best_ask - best_bid
            spread_bps = (spread / mid) * 10_000 if mid else None

        bid_depth = sum(q for _, q in bids)
        ask_depth = sum(q for _, q in asks)

        return {
            "symbol": pair,
            "last_update_id": raw.get("lastUpdateId"),
            "bids": bids,
            "asks": asks,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "mid": mid,
            "spread": spread,
            "spread_bps": round(spread_bps, 4) if spread_bps is not None else None,
            "bid_depth_base": bid_depth,
            "ask_depth_base": ask_depth,
            "levels": limit,
            "provider": "binance_public",
        }

    async def get_ticker_24h(self, symbol: str) -> dict[str, Any]:
        pair = to_binance_symbol(symbol)
        raw = await self._get("/api/v3/ticker/24hr", {"symbol": pair})
        return {
            "symbol": pair,
            "price": float(raw["lastPrice"]) if raw.get("lastPrice") is not None else None,
            "price_change_pct": float(raw["priceChangePercent"]) if raw.get("priceChangePercent") is not None else None,
            "high": float(raw["highPrice"]) if raw.get("highPrice") is not None else None,
            "low": float(raw["lowPrice"]) if raw.get("lowPrice") is not None else None,
            "volume": float(raw["volume"]) if raw.get("volume") is not None else None,
            "quote_volume": float(raw["quoteVolume"]) if raw.get("quoteVolume") is not None else None,
            "provider": "binance_public",
        }

    async def health(self) -> dict[str, Any]:
        ok = await self.ping()
        return {
            "provider": "binance_public",
            "base_url": self.base_url,
            "status": "healthy" if ok else "unavailable",
            "healthy": ok,
            "auth_required": False,
            "trading_enabled": False,
        }


binance_public = BinancePublicClient()
