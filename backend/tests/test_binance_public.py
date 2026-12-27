import pytest

from app.market_data.binance_public import to_binance_symbol, BinancePublicClient
from app.core.exceptions import MarketDataError


def test_to_binance_symbol():
    assert to_binance_symbol("btc") == "BTCUSDT"
    assert to_binance_symbol("BTCUSDT") == "BTCUSDT"
    assert to_binance_symbol("eth/usdt") == "ETHUSDT"


def test_to_binance_symbol_empty():
    with pytest.raises(MarketDataError):
        to_binance_symbol("")


@pytest.mark.asyncio
async def test_binance_ping_and_klines():
    client = BinancePublicClient()
    ok = await client.ping()
    if not ok:
        pytest.skip("Binance public API unreachable from this environment")
    candles = await client.get_klines("BTC", interval="1h", limit=10)
    assert len(candles) >= 5
    assert "close" in candles[-1]
    assert candles[-1]["close"] > 0


@pytest.mark.asyncio
async def test_binance_depth():
    client = BinancePublicClient()
    if not await client.ping():
        pytest.skip("Binance public API unreachable from this environment")
    book = await client.get_depth("BTC", limit=10)
    assert book["best_bid"] is not None
    assert book["best_ask"] is not None
    assert book["best_ask"] >= book["best_bid"]
