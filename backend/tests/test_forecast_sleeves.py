from app.services.forecast import (
    blended_return_pct,
    current_sleeve_state,
    forward_sleeve_weights,
    new_money_weights,
    project_sleeves,
    sleeve_return_rates,
)


def test_forward_weights_follow_account_and_index_mix():
    config = {
        "mainland": "92",
        "hk": "8",
        "nasdaq": "65",
        "sp500": "35",
        "hk_nasdaq": "100",
        "hk_sp500": "0",
    }

    weights = forward_sleeve_weights(config)

    assert round(weights["nasdaq"], 4) == 0.678
    assert round(weights["sp500"], 4) == 0.322


def test_new_money_blend_uses_nasdaq_spread():
    weights = {"nasdaq": 0.678, "sp500": 0.322}
    rates = sleeve_return_rates(8, 2)

    assert rates == {"sp500": 8.0, "nasdaq": 10.0}
    assert round(blended_return_pct(rates, weights), 2) == 9.36


def test_existing_holdings_compound_separately_from_new_money():
    nasdaq_only = project_sleeves(
        {"nasdaq": 100.0, "sp500": 0.0},
        {"nasdaq": 100.0, "sp500": 0.0},
        2026,
        1,
        sleeve_return_rates(8, 2),
        {2026: {"nasdaq": 0.0, "sp500": 0.0}},
    )
    sp500_only = project_sleeves(
        {"nasdaq": 0.0, "sp500": 100.0},
        {"nasdaq": 0.0, "sp500": 100.0},
        2026,
        1,
        sleeve_return_rates(8, 2),
        {2026: {"nasdaq": 0.0, "sp500": 0.0}},
    )

    assert nasdaq_only["final_assets_cny"] == 110.0
    assert sp500_only["final_assets_cny"] == 108.0


def test_new_contribution_follows_sleeve_split():
    heavy_nasdaq = project_sleeves(
        {"nasdaq": 0.0, "sp500": 0.0},
        {"nasdaq": 0.0, "sp500": 0.0},
        2026,
        1,
        sleeve_return_rates(8, 2),
        {2026: {"nasdaq": 100.0, "sp500": 0.0}},
    )
    heavy_sp500 = project_sleeves(
        {"nasdaq": 0.0, "sp500": 0.0},
        {"nasdaq": 0.0, "sp500": 0.0},
        2026,
        1,
        sleeve_return_rates(8, 2),
        {2026: {"nasdaq": 0.0, "sp500": 100.0}},
    )

    assert heavy_nasdaq["final_assets_cny"] == 110.0
    assert heavy_sp500["final_assets_cny"] == 108.0


def test_current_principal_follows_market_value_split():
    assets, principal, current_pct = current_sleeve_state(
        {
            "total_assets_cny": 200.0,
            "net_investment_cny": 150.0,
            "holdings": [
                {"category": "nasdaq", "market_value_cny": 50.0},
                {"category": "sp500", "market_value_cny": 150.0},
            ],
        }
    )

    assert assets == {"nasdaq": 50.0, "sp500": 150.0}
    assert principal == {"nasdaq": 37.5, "sp500": 112.5}
    assert current_pct == {"nasdaq": 25.0, "sp500": 75.0}


def test_new_money_weights_use_actual_plan_split():
    weights = new_money_weights(
        {
            2026: {"nasdaq": 80.0, "sp500": 20.0},
            2027: {"nasdaq": 20.0, "sp500": 80.0},
        },
        {"nasdaq": 0.7, "sp500": 0.3},
    )

    assert weights == {"nasdaq": 0.5, "sp500": 0.5}
