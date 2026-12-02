"""危机加仓：指数相对三年高点回撤达到档位时追加预算。

回撤 20/30/40% → ×0.5 / ×1.0 / ×1.5。
只有回撤已到 40% 且 VIX≥35 时，倍数再升到 ×2.0。
额外预算 = 倍数 × 当次定投额，并受年度上限约束。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Optional, Tuple

# 回撤档 → 倍数。VIX 不作为入场条件。
CRISIS_MULT_TABLE: Tuple[Tuple[float, float], ...] = (
    (40.0, 1.5),
    (30.0, 1.0),
    (20.0, 0.5),
)

CRISIS_LOOKBACK_DAYS = 1095
VIX_DEEP_DRAWDOWN = 40.0
VIX_DEEP_LEVEL = 35.0
VIX_DEEP_MULTIPLIER = 2.0
MAX_SINGLE_MULTIPLIER = 2.0


def index_drawdown_pct(
    series: Dict[date, float],
    as_of: date,
    lookback_days: int = 365,
) -> Optional[float]:
    """as_of 收盘相对 lookback 窗口内高点的回撤（%）。"""
    if not series:
        return None
    window_start = as_of - timedelta(days=lookback_days)
    candidates = [(d, p) for d, p in series.items() if d <= as_of and p and p > 0]
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    current = candidates[-1][1]
    peak = None
    for day, price in candidates:
        if day < window_start:
            continue
        peak = price if peak is None or price > peak else peak
    if peak is None or peak <= 0:
        return None
    return float((peak - current) / peak * 100.0)


def crisis_multiplier(vix_level: Optional[float], drawdown_pct: Optional[float]) -> float:
    """按回撤档返回倍数。深度回撤同时 VIX≥35 时升到 ×2。"""
    if drawdown_pct is None:
        return 0.0
    multiplier = 0.0
    for threshold, value in CRISIS_MULT_TABLE:
        if drawdown_pct >= threshold:
            multiplier = value
            break
    if (
        multiplier > 0
        and drawdown_pct >= VIX_DEEP_DRAWDOWN
        and vix_level is not None
        and vix_level >= VIX_DEEP_LEVEL
    ):
        multiplier = VIX_DEEP_MULTIPLIER
    return min(multiplier, MAX_SINGLE_MULTIPLIER)


def crisis_cash_ceiling(cash_available: float, annual_remaining: float) -> float:
    """未填写可用现金时，用本年度剩余额度作为已预留现金。"""
    remaining = max(float(annual_remaining), 0.0)
    cash = max(float(cash_available), 0.0)
    if cash <= 0:
        return remaining
    return min(cash, remaining)


def crisis_reason(vix_level: Optional[float], drawdown_pct: Optional[float], multiplier: float) -> str:
    if drawdown_pct is None:
        return "回撤未知"
    text = f"回撤 {drawdown_pct:.1f}%"
    if (
        multiplier >= VIX_DEEP_MULTIPLIER
        and drawdown_pct >= VIX_DEEP_DRAWDOWN
        and vix_level is not None
        and vix_level >= VIX_DEEP_LEVEL
    ):
        return f"{text} 且 VIX {vix_level:.1f}"
    return text


def resolve_crisis_boost(
    *,
    vix_level: Optional[float],
    drawdown_pct: Optional[float],
    base_amount: float,
    lookback_days: int = 365,
    annual_cap_amount: Optional[float] = None,
    annual_used_amount: float = 0.0,
) -> dict:
    """根据 VIX 与回撤计算直接追加预算。"""
    mult = min(crisis_multiplier(vix_level, drawdown_pct), MAX_SINGLE_MULTIPLIER)
    raw_extra = round(max(base_amount, 0.0) * mult, 2) if mult > 0 else 0.0
    annual_remaining = None
    if annual_cap_amount is not None:
        annual_remaining = max(float(annual_cap_amount) - float(annual_used_amount), 0.0)
    extra = min(raw_extra, annual_remaining) if annual_remaining is not None else raw_extra
    extra = round(extra, 2)
    tier = None
    if drawdown_pct is not None:
        for threshold, _value in CRISIS_MULT_TABLE:
            if drawdown_pct >= threshold:
                tier = int(threshold)
                break
    return {
        "triggered": extra > 0,
        "vix_level": round(float(vix_level), 2) if vix_level is not None else None,
        "drawdown_pct": round(float(drawdown_pct), 2) if drawdown_pct is not None else None,
        "tier": tier,
        "multiplier": round(mult, 4),
        "base_amount": round(base_amount, 2),
        "raw_extra_amount": raw_extra,
        "extra_amount": extra,
        "annual_cap_amount": round(float(annual_cap_amount), 2)
        if annual_cap_amount is not None
        else None,
        "annual_used_amount": round(max(float(annual_used_amount), 0.0), 2),
        "annual_remaining_amount": round(annual_remaining, 2)
        if annual_remaining is not None
        else None,
        "annual_cap_reached": raw_extra > extra,
        "lookback_days": lookback_days,
        "note": None
        if extra <= 0
        else (
            f"危机加仓 ×{mult:.2f}（VIX {vix_level:.1f} ∧ 回撤 {drawdown_pct:.1f}%）"
            f" +{extra:,.2f}"
        ),
    }


def max_index_drawdown_pct(
    nasdaq_series: Dict[date, float],
    sp500_series: Dict[date, float],
    as_of: date,
    lookback_days: int = 365,
) -> Tuple[Optional[float], Optional[str]]:
    """取纳指/标普较大回撤及其类别。"""
    best_dd = None
    best_cat = None
    for category, series in (("nasdaq", nasdaq_series), ("sp500", sp500_series)):
        dd = index_drawdown_pct(series, as_of, lookback_days)
        if dd is None:
            continue
        if best_dd is None or dd > best_dd:
            best_dd = dd
            best_cat = category
    return best_dd, best_cat
