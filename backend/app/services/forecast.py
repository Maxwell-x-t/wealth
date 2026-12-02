from __future__ import annotations

import random
from datetime import date
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.account_plan import resolve_all_account_settings
from app.services.allocation_targets import resolve_account_index_targets
from app.services.dca_schedule_core import latest_dca_amount
from app.services.investment_plan import generate_investment_plans
from app.services.returns import compute_dashboard_metrics


SCENARIO_META = (
    ("pessimistic", "悲观"),
    ("neutral", "中性"),
    ("optimistic", "乐观"),
)
SLEEVES = ("nasdaq", "sp500")
DEFAULT_NASDAQ_SPREAD_PCT = 2.0


def nasdaq_spread_pct(config: dict, override: Optional[float] = None) -> float:
    if override is not None:
        return float(override)
    raw = config.get("forecast_nasdaq_spread_pct", DEFAULT_NASDAQ_SPREAD_PCT)
    if raw in (None, ""):
        return DEFAULT_NASDAQ_SPREAD_PCT
    return float(raw)


def sleeve_return_rates(sp500_rate: float, spread: float) -> Dict[str, float]:
    base = float(sp500_rate)
    return {"sp500": base, "nasdaq": base + float(spread)}


def blended_return_pct(rates: Dict[str, float], weights: Dict[str, float]) -> float:
    return rates["nasdaq"] * weights["nasdaq"] + rates["sp500"] * weights["sp500"]


def forward_sleeve_weights(config: dict) -> Dict[str, float]:
    """以后新钱的纳指/标普权重：账户比例 × 该账户的指数比例。"""
    mainland = float(config.get("mainland") or 0)
    hk = float(config.get("hk") or 0)
    total = mainland + hk
    if total <= 0:
        mainland, hk, total = 60.0, 40.0, 100.0
    nasdaq = 0.0
    sp500 = 0.0
    for key, share in (("mainland", mainland), ("hk", hk)):
        nasdaq_pct, sp500_pct = resolve_account_index_targets(config, key)
        denom = nasdaq_pct + sp500_pct
        if denom <= 0:
            nasdaq_pct, sp500_pct, denom = 50.0, 50.0, 100.0
        nasdaq += (share / total) * (nasdaq_pct / denom)
        sp500 += (share / total) * (sp500_pct / denom)
    weight_total = nasdaq + sp500
    if weight_total <= 0:
        return {"nasdaq": 0.5, "sp500": 0.5}
    return {"nasdaq": nasdaq / weight_total, "sp500": sp500 / weight_total}


def current_sleeve_state(metrics: dict) -> tuple[Dict[str, float], Dict[str, float], Dict[str, float]]:
    """现有资产和本金按当前市值拆到纳指、标普。"""
    assets = {cat: 0.0 for cat in SLEEVES}
    for holding in metrics.get("holdings") or []:
        category = getattr(holding.get("category"), "value", holding.get("category"))
        if category in assets:
            assets[category] += float(holding.get("market_value_cny") or 0)
    total_assets = float(metrics.get("total_assets_cny") or 0)
    known = sum(assets.values())
    if total_assets > 0 and known <= 0:
        assets["nasdaq"] = total_assets
        known = total_assets
    elif known > 0 and abs(known - total_assets) > 0.01:
        scale = total_assets / known
        assets = {cat: value * scale for cat, value in assets.items()}
        known = total_assets
    principal_total = float(metrics.get("net_investment_cny") or 0)
    if known > 0:
        principal = {cat: principal_total * assets[cat] / known for cat in SLEEVES}
        current_pct = {cat: assets[cat] / known * 100 for cat in SLEEVES}
    else:
        principal = {cat: 0.0 for cat in SLEEVES}
        current_pct = {cat: 0.0 for cat in SLEEVES}
    return assets, principal, current_pct


def _annual_contribution_fallback(config: dict) -> float:
    settings = resolve_all_account_settings(config)
    monthly = sum(latest_dca_amount(item["dca_amount_schedule"]) for item in settings.values())
    return monthly * 12


def _build_contribution_by_year(
    db: Session,
    config: dict,
    start: date,
    years: int,
) -> Dict[int, dict]:
    end = date(start.year + years - 1, 12, 31)
    plans = generate_investment_plans(db, config, start=start, end=end)
    weights = forward_sleeve_weights(config)
    by_year: Dict[int, dict] = {}

    for item in plans:
        if item["status"] in ("merged", "done", "partial", "deferred"):
            continue
        if item["plan_date"] < start:
            continue
        year = item["plan_date"].year
        bucket = by_year.setdefault(year, _empty_contribution())
        amount = float(item["amount_cny"])
        bucket["total"] += amount
        if item["phase"] == "building":
            bucket["building"] += amount
        else:
            bucket["dca"] += amount
        category = getattr(item.get("category"), "value", item.get("category"))
        if category in SLEEVES:
            bucket[category] += amount

    fallback = _annual_contribution_fallback(config)
    for year in range(start.year, start.year + years):
        bucket = by_year.get(year)
        if bucket is None:
            by_year[year] = _split_contribution(fallback, weights)
            continue
        _fill_sleeve_gap(bucket, weights)

    return dict(sorted(by_year.items()))


def _empty_contribution() -> dict:
    return {"total": 0.0, "building": 0.0, "dca": 0.0, "nasdaq": 0.0, "sp500": 0.0}


def _split_contribution(amount: float, weights: Dict[str, float]) -> dict:
    return {
        "total": amount,
        "building": 0.0,
        "dca": amount,
        "nasdaq": amount * weights["nasdaq"],
        "sp500": amount * weights["sp500"],
    }


def _fill_sleeve_gap(bucket: dict, weights: Dict[str, float]) -> None:
    gap = float(bucket["total"]) - float(bucket["nasdaq"]) - float(bucket["sp500"])
    if abs(gap) < 0.005:
        return
    bucket["nasdaq"] += gap * weights["nasdaq"]
    bucket["sp500"] += gap * weights["sp500"]


def new_money_weights(by_year: Dict[int, dict], fallback: Dict[str, float]) -> Dict[str, float]:
    nasdaq = sum(float(values["nasdaq"]) for values in by_year.values())
    sp500 = sum(float(values["sp500"]) for values in by_year.values())
    total = nasdaq + sp500
    if total <= 0:
        return dict(fallback)
    return {"nasdaq": nasdaq / total, "sp500": sp500 / total}


def _deflate(nominal: float, inflation_rate: float, year_offset: int) -> float:
    if year_offset <= 0 or inflation_rate == 0:
        return nominal
    return nominal / ((1 + inflation_rate) ** year_offset)


def _percentile(sorted_values: List[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (len(sorted_values) - 1) * pct / 100.0
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    weight = rank - low
    return sorted_values[low] * (1 - weight) + sorted_values[high] * weight


def _enrich_point_with_inflation(point: dict, inflation_rate: float) -> dict:
    offset = int(point["year_offset"])
    assets = float(point["assets_cny"])
    principal = float(point["principal_cny"])
    assets_real = _deflate(assets, inflation_rate, offset)
    principal_real = _deflate(principal, inflation_rate, offset)
    profit_real = assets_real - principal_real
    point["assets_real_cny"] = round(assets_real, 2)
    point["principal_real_cny"] = round(principal_real, 2)
    point["profit_real_cny"] = round(profit_real, 2)
    point["return_rate_real"] = (
        round(profit_real / principal_real * 100, 2) if principal_real > 0 else None
    )
    return point


def _point(offset: int, year: int, label: str, assets: float, principal: float) -> dict:
    profit = assets - principal
    return {
        "year_offset": offset,
        "year": year,
        "year_label": label,
        "assets_cny": round(assets, 2),
        "principal_cny": round(principal, 2),
        "profit_cny": round(profit, 2),
        "return_rate": round(profit / principal * 100, 2) if principal > 0 else None,
    }


def project_sleeves(
    start_assets: Dict[str, float],
    start_principal: Dict[str, float],
    start_year: int,
    years: int,
    rates: Dict[str, float],
    contribution_by_year: Dict[int, dict],
    inflation_rate: Optional[float] = None,
    blended_rate: Optional[float] = None,
) -> dict:
    assets = {cat: float(start_assets.get(cat, 0.0)) for cat in SLEEVES}
    principal = {cat: float(start_principal.get(cat, 0.0)) for cat in SLEEVES}
    growth = {cat: float(rates[cat]) / 100.0 for cat in SLEEVES}
    points = [_point(0, start_year, "现在", sum(assets.values()), sum(principal.values()))]

    for offset in range(1, years + 1):
        contribution_year = start_year + offset - 1
        contrib = contribution_by_year.get(contribution_year) or {}
        for cat in SLEEVES:
            addition = float(contrib.get(cat, 0.0))
            assets[cat] = (assets[cat] + addition) * (1 + growth[cat])
            principal[cat] += addition
        points.append(
            _point(
                offset,
                contribution_year,
                f"{contribution_year}年末",
                sum(assets.values()),
                sum(principal.values()),
            )
        )

    if inflation_rate is not None:
        points = [_enrich_point_with_inflation(point, inflation_rate) for point in points]

    final = points[-1]
    result = {
        "annual_return_pct": round(float(blended_rate if blended_rate is not None else rates["sp500"]), 2),
        "sp500_return_pct": round(float(rates["sp500"]), 2),
        "nasdaq_return_pct": round(float(rates["nasdaq"]), 2),
        "points": points,
        "final_assets_cny": final["assets_cny"],
        "final_principal_cny": final["principal_cny"],
        "final_profit_cny": final["profit_cny"],
        "final_return_rate": final["return_rate"],
    }
    if inflation_rate is not None:
        result["final_assets_real_cny"] = final["assets_real_cny"]
        result["final_principal_real_cny"] = final["principal_real_cny"]
        result["final_profit_real_cny"] = final["profit_real_cny"]
        result["final_return_rate_real"] = final["return_rate_real"]
    return result


def _run_monte_carlo(
    start_assets: Dict[str, float],
    start_year: int,
    years: int,
    rates: Dict[str, float],
    volatility_pct: float,
    contribution_by_year: Dict[int, dict],
    paths: int,
    inflation_rate: Optional[float] = None,
    seed: int = 42,
    blended_rate: Optional[float] = None,
) -> dict:
    paths = max(50, min(int(paths), 2000))
    mean = {cat: float(rates[cat]) / 100.0 for cat in SLEEVES}
    vol = max(0.0, volatility_pct / 100.0)
    rng = random.Random(seed)

    matrix: List[List[float]] = []
    final_assets_list: List[float] = []

    for _ in range(paths):
        assets = {cat: float(start_assets.get(cat, 0.0)) for cat in SLEEVES}
        series = [sum(assets.values())]
        for offset in range(1, years + 1):
            contribution_year = start_year + offset - 1
            contrib = contribution_by_year.get(contribution_year) or {}
            for cat in SLEEVES:
                annual_return = max(rng.gauss(mean[cat], vol), -0.95)
                addition = float(contrib.get(cat, 0.0))
                assets[cat] = (assets[cat] + addition) * (1 + annual_return)
            series.append(sum(assets.values()))
        matrix.append(series)
        final_assets_list.append(series[-1])

    points = []
    for offset in range(years + 1):
        values = sorted(row[offset] for row in matrix)
        p10 = _percentile(values, 10)
        p50 = _percentile(values, 50)
        p90 = _percentile(values, 90)
        point = {
            "year_offset": offset,
            "year": start_year if offset == 0 else start_year + offset - 1,
            "year_label": "现在" if offset == 0 else f"{start_year + offset - 1}年末",
            "p10_cny": round(p10, 2),
            "p50_cny": round(p50, 2),
            "p90_cny": round(p90, 2),
        }
        if inflation_rate is not None:
            point["p10_real_cny"] = round(_deflate(p10, inflation_rate, offset), 2)
            point["p50_real_cny"] = round(_deflate(p50, inflation_rate, offset), 2)
            point["p90_real_cny"] = round(_deflate(p90, inflation_rate, offset), 2)
        points.append(point)

    finals = sorted(final_assets_list)
    result = {
        "paths": paths,
        "mean_return_pct": round(float(blended_rate if blended_rate is not None else rates["sp500"]), 2),
        "volatility_pct": volatility_pct,
        "points": points,
        "final_p10_cny": round(_percentile(finals, 10), 2),
        "final_p50_cny": round(_percentile(finals, 50), 2),
        "final_p90_cny": round(_percentile(finals, 90), 2),
    }
    if inflation_rate is not None:
        result["final_p10_real_cny"] = round(_deflate(result["final_p10_cny"], inflation_rate, years), 2)
        result["final_p50_real_cny"] = round(_deflate(result["final_p50_cny"], inflation_rate, years), 2)
        result["final_p90_real_cny"] = round(_deflate(result["final_p90_cny"], inflation_rate, years), 2)
    return result


def build_wealth_forecast(
    db: Session,
    config: dict,
    years: Optional[int] = None,
    pessimistic: Optional[float] = None,
    neutral: Optional[float] = None,
    optimistic: Optional[float] = None,
    use_inflation: bool = False,
    inflation_pct: Optional[float] = None,
    use_monte_carlo: bool = False,
    mc_volatility_pct: Optional[float] = None,
    mc_paths: Optional[int] = None,
    nasdaq_spread: Optional[float] = None,
) -> dict:
    years = int(years if years is not None else config.get("forecast_years", 20))
    years = max(1, min(years, 40))

    rates = {
        "pessimistic": float(
            pessimistic if pessimistic is not None else config.get("forecast_return_pessimistic", 4)
        ),
        "neutral": float(neutral if neutral is not None else config.get("forecast_return_neutral", 8)),
        "optimistic": float(
            optimistic if optimistic is not None else config.get("forecast_return_optimistic", 12)
        ),
    }

    inflation_rate = None
    inflation_pct_value = float(
        inflation_pct if inflation_pct is not None else config.get("forecast_inflation_pct", 2)
    )
    if use_inflation:
        inflation_rate = max(0.0, inflation_pct_value) / 100.0

    metrics = compute_dashboard_metrics(db, config, scope="index")
    start_assets = float(metrics["total_assets_cny"])
    start_principal = float(metrics["net_investment_cny"])
    sleeve_assets, sleeve_principal, current_pct = current_sleeve_state(metrics)
    today = date.today()
    spread = nasdaq_spread_pct(config, nasdaq_spread)
    fallback_weights = forward_sleeve_weights(config)

    contribution_detail = _build_contribution_by_year(db, config, today, years)
    money_weights = new_money_weights(contribution_detail, fallback_weights)
    scenarios = []
    for key, label in SCENARIO_META:
        sleeve_rates = sleeve_return_rates(rates[key], spread)
        projected = project_sleeves(
            sleeve_assets,
            sleeve_principal,
            today.year,
            years,
            sleeve_rates,
            contribution_detail,
            inflation_rate=inflation_rate,
            blended_rate=blended_return_pct(sleeve_rates, money_weights),
        )
        scenarios.append({"key": key, "label": label, **projected})

    result = {
        "current_assets_cny": round(start_assets, 2),
        "current_net_investment_cny": round(start_principal, 2),
        "years": years,
        "rates": rates,
        "nasdaq_spread_pct": round(spread, 2),
        "current_nasdaq_pct": round(current_pct["nasdaq"], 2),
        "current_sp500_pct": round(current_pct["sp500"], 2),
        "new_money_nasdaq_pct": round(money_weights["nasdaq"] * 100, 2),
        "new_money_sp500_pct": round(money_weights["sp500"] * 100, 2),
        "use_inflation": use_inflation,
        "inflation_pct": inflation_pct_value if use_inflation else None,
        "use_monte_carlo": use_monte_carlo,
        "contribution_by_year": [
            {
                "year": year,
                "amount_cny": round(values["total"], 2),
                "building_cny": round(values["building"], 2),
                "dca_cny": round(values["dca"], 2),
            }
            for year, values in contribution_detail.items()
        ],
        "scenarios": scenarios,
        "monte_carlo": None,
    }

    if use_monte_carlo:
        volatility = float(
            mc_volatility_pct
            if mc_volatility_pct is not None
            else config.get("forecast_mc_volatility", 15)
        )
        paths = int(mc_paths if mc_paths is not None else config.get("forecast_mc_paths", 500))
        neutral_rates = sleeve_return_rates(rates["neutral"], spread)
        result["monte_carlo"] = _run_monte_carlo(
            sleeve_assets,
            today.year,
            years,
            neutral_rates,
            volatility,
            contribution_detail,
            paths,
            inflation_rate=inflation_rate,
            blended_rate=blended_return_pct(neutral_rates, money_weights),
        )

    return result
