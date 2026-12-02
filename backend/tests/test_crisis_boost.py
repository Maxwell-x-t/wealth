from app.services.dca_crisis_boost import (
    crisis_cash_ceiling,
    crisis_multiplier,
    crisis_reason,
)


def test_drawdown_tiers_ignore_ordinary_vix():
    assert crisis_multiplier(18, 19.9) == 0
    assert crisis_multiplier(40, 19.9) == 0
    assert crisis_multiplier(18, 20) == 0.5
    assert crisis_multiplier(30, 30) == 1.0
    assert crisis_multiplier(34.9, 40) == 1.5
    assert crisis_multiplier(None, 25) == 0.5


def test_deep_drawdown_with_high_vix_adds_one_tier():
    assert crisis_multiplier(35, 40) == 2.0
    assert crisis_multiplier(35, 39.9) == 1.0
    assert crisis_reason(35, 40, 2.0) == "回撤 40.0% 且 VIX 35.0"
    assert crisis_reason(20, 22, 0.5) == "回撤 22.0%"


def test_missing_cash_uses_annual_reserve():
    assert crisis_cash_ceiling(0, 8000) == 8000
    assert crisis_cash_ceiling(3000, 8000) == 3000
    assert crisis_cash_ceiling(9000, 8000) == 8000
