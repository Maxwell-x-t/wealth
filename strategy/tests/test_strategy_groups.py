"""分组股息阈值与全局份数结构。"""

from pathlib import Path

import pytest

from dividend_grid.grid import GridConfig, decide
from dividend_grid.models import Stock
from dividend_grid.report import _msg_price_txt, _price_ladder_str
from dividend_grid.strategy_groups import parse_strategy_groups, save_strategy_groups


def test_parse_defaults_when_share_structure_missing():
    config = parse_strategy_groups({
        "default": {"buy": [5.1, 5.6, 6.0], "sell": [4.9, 4.6, 4.2]},
    })
    assert config.share_structure.buy_targets == (6.0, 9.0, 12.0)
    assert config.share_structure.sell_keeps == (9.0, 6.0, 2.0)
    assert "default" in config.groups


def test_custom_share_structure_drives_decide():
    cfg = GridConfig(buy_targets=(4, 8, 10), sell_keeps=(7, 5, 1))
    stock = Stock("a", "A", 6.0, price=20.0)
    buy = decide(stock, 0, cfg)
    assert buy.target_shares == 10
    assert [count for count, _ in buy.buy_price_ladder] == [4, 8, 10]
    sell = decide(Stock("a", "A", 4.0, price=20.0), 10, cfg)
    assert sell.target_shares == 1
    assert [count for count, _ in sell.sell_price_ladder] == [7, 5, 1]


def test_reject_invalid_thresholds_and_shares():
    with pytest.raises(ValueError, match="买入目标份数"):
        parse_strategy_groups({"share_structure": {"buy_targets": [6, 6, 12], "sell_keeps": [9, 6, 2]},
                               "default": {"buy": [5.1, 5.6, 6.0], "sell": [4.9, 4.6, 4.2]}})
    with pytest.raises(ValueError, match="持有带"):
        parse_strategy_groups({"default": {"buy": [5.1, 5.6, 6.0], "sell": [5.1, 4.6, 4.2]}})


def test_save_round_trip(tmp_path: Path):
    path = tmp_path / "strategy_groups.json"
    config = parse_strategy_groups({
        "share_structure": {"buy_targets": [5, 8, 11], "sell_keeps": [8, 5, 2]},
        "default": {"buy": [5.1, 5.6, 6.0], "sell": [4.9, 4.6, 4.2]},
        "金融": {"buy": [5.5, 6.0, 6.5], "sell": [4.9, 4.6, 4.2]},
    })
    save_strategy_groups(path, config)
    loaded = parse_strategy_groups(__import__("json").loads(path.read_text(encoding="utf-8")))
    assert loaded.share_structure.buy_targets == (5.0, 8.0, 11.0)
    assert loaded.groups["金融"].buy == (5.5, 6.0, 6.5)


def test_reminder_price_text_includes_yields():
    stock = Stock("a", "A", 5.51, price=21.0)
    decision = decide(stock, 0, GridConfig())
    text = _msg_price_txt(decision)
    assert "买 " in text
    assert "(5.1%)" in text and "(5.6%)" in text and "(6%)" in text
    assert _price_ladder_str(decision.buy_price_ladder, decision.buy_thresholds).count("%") == 3
