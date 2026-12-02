from __future__ import annotations

from typing import List, Optional

from sqlalchemy.orm import Session

from app.services.forecast import (
    SLEEVES,
    _annual_contribution_fallback,
    _build_contribution_by_year,
    _split_contribution,
    blended_return_pct,
    current_sleeve_state,
    forward_sleeve_weights,
    nasdaq_spread_pct,
    new_money_weights,
    project_sleeves,
    sleeve_return_rates,
)
from app.services.returns import compute_dashboard_metrics

# 历史熊市参考跌幅（示意，非精确回测）
HISTORICAL_CRASHES = (
    {"key": "2008", "label": "2008 金融危机", "drawdown_pct": 50},
    {"key": "2020", "label": "2020 疫情冲击", "drawdown_pct": 30},
    {"key": "2022", "label": "2022 熊市", "drawdown_pct": 25},
)

DEFAULT_DRAWDOWNS = (30, 40, 50)


def _recovery_years(
    crashed_assets: dict,
    target_assets: float,
    annual_contribution: float,
    weights: dict,
    rates: dict,
    max_years: int = 40,
) -> Optional[int]:
    assets = {cat: float(crashed_assets.get(cat, 0.0)) for cat in SLEEVES}
    if sum(assets.values()) >= target_assets:
        return 0
    growth = {cat: float(rates[cat]) / 100.0 for cat in SLEEVES}
    addition = {cat: annual_contribution * weights[cat] for cat in SLEEVES}
    for year in range(1, max_years + 1):
        for cat in SLEEVES:
            assets[cat] = (assets[cat] + addition[cat]) * (1 + growth[cat])
        if sum(assets.values()) >= target_assets:
            return year
    return None


def _build_scenario(
    label: str,
    key: str,
    drawdown_pct: float,
    current_assets: float,
    sleeve_assets: dict,
    sleeve_principal: dict,
    annual_contribution: float,
    weights: dict,
    rates: dict,
    blended_rate: float,
    horizon_years: int,
    start_year: int,
) -> dict:
    drawdown = max(0.0, min(float(drawdown_pct), 99.0)) / 100.0
    crashed = {cat: float(sleeve_assets.get(cat, 0.0)) * (1 - drawdown) for cat in SLEEVES}
    after_crash = sum(crashed.values())
    loss = current_assets - after_crash
    recovery = _recovery_years(crashed, current_assets, annual_contribution, weights, rates)
    contributions = {
        start_year + offset - 1: _split_contribution(annual_contribution, weights)
        for offset in range(1, horizon_years + 1)
    }
    projected = project_sleeves(
        crashed,
        sleeve_principal,
        start_year,
        horizon_years,
        rates,
        contributions,
        blended_rate=blended_rate,
    )
    points = [{"year_offset": point["year_offset"], "assets_cny": point["assets_cny"]} for point in projected["points"]]
    final_assets = points[-1]["assets_cny"]
    final_principal = projected["final_principal_cny"]
    final_profit = final_assets - final_principal

    return {
        "key": key,
        "label": label,
        "drawdown_pct": round(drawdown * 100, 2),
        "assets_after_crash_cny": round(after_crash, 2),
        "loss_cny": round(loss, 2),
        "recovery_years": recovery,
        "recovery_return_pct": round(blended_rate, 2),
        "horizon_years": horizon_years,
        "final_assets_cny": final_assets,
        "final_principal_cny": round(final_principal, 2),
        "final_profit_cny": round(final_profit, 2),
        "final_return_rate": round(final_profit / final_principal * 100, 2) if final_principal > 0 else None,
        "points": points,
    }


def build_risk_simulation(
    db: Session,
    config: dict,
    drawdowns: Optional[List[float]] = None,
    recovery_return_pct: Optional[float] = None,
    horizon_years: Optional[int] = None,
    nasdaq_spread: Optional[float] = None,
) -> dict:
    from datetime import date

    metrics = compute_dashboard_metrics(db, config, scope="index")
    current_assets = float(metrics["total_assets_cny"])
    current_principal = float(metrics["net_investment_cny"])
    sleeve_assets, sleeve_principal, _current_pct = current_sleeve_state(metrics)
    horizon_years = int(horizon_years if horizon_years is not None else config.get("forecast_years", 20))
    horizon_years = max(1, min(horizon_years, 40))
    start_year = date.today().year
    contribution_by_year = _build_contribution_by_year(db, config, date.today(), horizon_years)
    weights = new_money_weights(contribution_by_year, forward_sleeve_weights(config))
    first_year = contribution_by_year.get(start_year) or {}
    annual_contribution = float(first_year.get("total") or _annual_contribution_fallback(config))

    sp500_rate = float(
        recovery_return_pct
        if recovery_return_pct is not None
        else config.get("forecast_return_neutral", 8)
    )
    rates = sleeve_return_rates(sp500_rate, nasdaq_spread_pct(config, nasdaq_spread))
    blended = blended_return_pct(rates, weights)
    shared = dict(
        current_assets=current_assets,
        sleeve_assets=sleeve_assets,
        sleeve_principal=sleeve_principal,
        annual_contribution=annual_contribution,
        weights=weights,
        rates=rates,
        blended_rate=blended,
        horizon_years=horizon_years,
        start_year=start_year,
    )

    drawdown_list = drawdowns if drawdowns else list(DEFAULT_DRAWDOWNS)
    custom_scenarios = [
        _build_scenario(label=f"跌幅 {int(d)}%", key=f"dd_{int(d)}", drawdown_pct=d, **shared)
        for d in drawdown_list
    ]

    historical = [
        _build_scenario(label=item["label"], key=item["key"], drawdown_pct=item["drawdown_pct"], **shared)
        for item in HISTORICAL_CRASHES
    ]

    return {
        "current_assets_cny": round(current_assets, 2),
        "current_net_investment_cny": round(current_principal, 2),
        "annual_contribution_cny": round(annual_contribution, 2),
        "recovery_return_pct": round(blended, 2),
        "horizon_years": horizon_years,
        "custom_scenarios": custom_scenarios,
        "historical_scenarios": historical,
    }
