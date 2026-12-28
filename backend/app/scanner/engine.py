"""Scanner engine orchestration."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

from ..config import settings
from ..market_data.binance_public import binance_public, to_binance_symbol, MarketType
from .analyze import analyze_pair, ScannerResult

logger = logging.getLogger("groktrade.scanner")


class ScannerEngine:
    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, ScannerResult]] = {}
        self._ttl = settings.scanner_cache_ttl_seconds
        self._lock = asyncio.Lock()
        self._last_rankings: dict[str, Any] = {}
        self._scanning = False

    def _key(self, symbol: str, market: str, interval: str) -> str:
        return f"{market}:{symbol}:{interval}"

    async def get_cached_or_analyze(
        self,
        symbol: str,
        market: MarketType = "spot",
        interval: str = "1h",
        force: bool = False,
    ) -> ScannerResult:
        k = self._key(to_binance_symbol(symbol), market, interval)
        now = time.time()
        if not force:
            hit = self._cache.get(k)
            if hit and (now - hit[0]) < self._ttl:
                return hit[1]
        result = await analyze_pair(symbol, market=market, interval=interval)
        async with self._lock:
            self._cache[k] = (now, result)
        return result

    async def scan_universe(
        self,
        market: MarketType = "spot",
        interval: str = "1h",
        max_pairs: int | None = None,
        min_quote_volume: float = 500_000,
    ) -> dict[str, Any]:
        if self._scanning:
            return self._last_rankings or {
                "status": "busy",
                "message": "Scan already in progress",
                "market": market,
            }
        self._scanning = True
        started = time.time()
        try:
            info = await binance_public.get_exchange_info(market)
            symbols = [s["symbol"] for s in info.get("symbols") or []]
            tickers = await binance_public.get_ticker_24h(None, market=market)
            vol_map: dict[str, float] = {}
            change_map: dict[str, float] = {}
            if isinstance(tickers, list):
                for t in tickers:
                    sym = t.get("symbol")
                    if not sym:
                        continue
                    vol_map[sym] = float(t.get("quote_volume") or 0)
                    change_map[sym] = float(t.get("price_change_pct") or 0)

            eligible = [s for s in symbols if vol_map.get(s, 0) >= min_quote_volume]
            eligible.sort(key=lambda s: vol_map.get(s, 0), reverse=True)
            cap = max_pairs or settings.scanner_max_pairs
            eligible = eligible[:cap]

            sem = asyncio.Semaphore(4)

            async def _one(sym: str) -> ScannerResult | None:
                async with sem:
                    try:
                        r = await analyze_pair(
                            sym, market=market, interval=interval,
                            multi_tf=False, include_futures_meta=False,
                        )
                        r.volume_24h_quote = vol_map.get(sym)
                        r.change_24h_pct = change_map.get(sym)
                        async with self._lock:
                            self._cache[self._key(sym, market, interval)] = (time.time(), r)
                        return r
                    except Exception as exc:
                        logger.debug("Scan skip %s: %s", sym, exc)
                        return None

            batch = await asyncio.gather(*[_one(s) for s in eligible])
            results = [r for r in batch if r is not None]

            bullish = sorted(
                [r for r in results if r.setup == "bullish"],
                key=lambda x: x.score, reverse=True,
            )
            bearish = sorted(
                [r for r in results if r.setup == "bearish"],
                key=lambda x: x.score,
            )
            waiting = [r for r in results if r.setup == "waiting"]
            neutral = [r for r in results if r.setup == "neutral"]
            high_vol = sorted(results, key=lambda x: x.volume_24h_quote or 0, reverse=True)[:20]
            high_atr = sorted(
                [r for r in results if r.atr_pct],
                key=lambda x: x.atr_pct or 0, reverse=True,
            )[:20]
            trending = sorted(results, key=lambda x: abs(x.change_24h_pct or 0), reverse=True)[:20]

            payload = {
                "status": "ok",
                "market": market,
                "interval": interval,
                "scanned": len(results),
                "eligible_cap": cap,
                "min_quote_volume": min_quote_volume,
                "duration_sec": round(time.time() - started, 2),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "bullish": [r.to_dict() for r in bullish[:30]],
                "bearish": [r.to_dict() for r in bearish[:30]],
                "waiting": [r.to_dict() for r in waiting[:20]],
                "neutral": [r.to_dict() for r in neutral[:20]],
                "high_volume": [r.to_dict() for r in high_vol],
                "high_volatility": [r.to_dict() for r in high_atr],
                "trending": [r.to_dict() for r in trending],
                "disclaimer": (
                    "Scores are directional technical consensus, NOT probability of profit. "
                    "Research only — no live orders."
                ),
            }
            self._last_rankings = payload
            return payload
        finally:
            self._scanning = False

    def last_rankings(self) -> dict[str, Any]:
        return self._last_rankings or {"status": "empty", "message": "No scan run yet"}


scanner_engine = ScannerEngine()
