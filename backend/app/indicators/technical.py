"""Deterministic technical indicators. Pure functions over numeric series."""

from __future__ import annotations

from typing import Sequence

import numpy as np


def _to_array(values: Sequence[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    return arr[~np.isnan(arr)]


def ema(values: Sequence[float], period: int) -> float | None:
    arr = _to_array(values)
    if len(arr) < period:
        return None
    alpha = 2 / (period + 1)
    result = arr[0]
    for v in arr[1:]:
        result = alpha * v + (1 - alpha) * result
    return float(result)


def rsi(values: Sequence[float], period: int = 14) -> float | None:
    arr = _to_array(values)
    if len(arr) < period + 1:
        return None
    deltas = np.diff(arr)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = np.mean(gains[-period:])
    avg_loss = np.mean(losses[-period:])
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return float(100 - (100 / (1 + rs)))


def macd(
    values: Sequence[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> dict[str, float | None]:
    arr = _to_array(values)
    if len(arr) < slow + signal:
        return {"macd": None, "signal": None, "histogram": None}

    def _ema_series(data: np.ndarray, period: int) -> np.ndarray:
        alpha = 2 / (period + 1)
        out = np.empty_like(data)
        out[0] = data[0]
        for i in range(1, len(data)):
            out[i] = alpha * data[i] + (1 - alpha) * out[i - 1]
        return out

    ema_fast = _ema_series(arr, fast)
    ema_slow = _ema_series(arr, slow)
    macd_line = ema_fast - ema_slow
    signal_line = _ema_series(macd_line, signal)
    hist = macd_line - signal_line
    return {
        "macd": float(macd_line[-1]),
        "signal": float(signal_line[-1]),
        "histogram": float(hist[-1]),
    }


def atr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> float | None:
    h = _to_array(highs)
    l = _to_array(lows)
    c = _to_array(closes)
    n = min(len(h), len(l), len(c))
    if n < period + 1:
        return None
    h, l, c = h[-n:], l[-n:], c[-n:]
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    return float(np.mean(tr[-period:]))


def bollinger_bands(
    values: Sequence[float],
    period: int = 20,
    num_std: float = 2.0,
) -> dict[str, float | None]:
    arr = _to_array(values)
    if len(arr) < period:
        return {"upper": None, "middle": None, "lower": None, "bandwidth": None}
    window = arr[-period:]
    middle = float(np.mean(window))
    std = float(np.std(window, ddof=0))
    upper = middle + num_std * std
    lower = middle - num_std * std
    bandwidth = (upper - lower) / middle if middle else None
    return {
        "upper": upper,
        "middle": middle,
        "lower": lower,
        "bandwidth": float(bandwidth) if bandwidth is not None else None,
    }


def stochastic_rsi(values: Sequence[float], period: int = 14) -> float | None:
    arr = _to_array(values)
    if len(arr) < period * 2:
        return None
    # Compute RSI series naively for the window
    rsi_vals = []
    for i in range(period, len(arr)):
        window = arr[i - period : i + 1]
        r = rsi(window, period)
        if r is not None:
            rsi_vals.append(r)
    if len(rsi_vals) < period:
        return None
    recent = rsi_vals[-period:]
    lo, hi = min(recent), max(recent)
    if hi == lo:
        return 50.0
    return float((recent[-1] - lo) / (hi - lo) * 100)


def volume_sma(volumes: Sequence[float], period: int = 20) -> float | None:
    arr = _to_array(volumes)
    if len(arr) < period:
        return None
    return float(np.mean(arr[-period:]))
