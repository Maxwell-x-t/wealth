"""行业分组股息阈值 + 全局份数结构的读写。"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path

from .grid import (
    BUY_TARGETS,
    DEFAULT_BUY,
    DEFAULT_SELL,
    DEFAULT_SELL_KEEPS,
    GroupThresholds,
)


@dataclass(frozen=True)
class ShareStructure:
    buy_targets: tuple[float, float, float] = BUY_TARGETS
    sell_keeps: tuple[float, float, float] = DEFAULT_SELL_KEEPS

    def __post_init__(self) -> None:
        _validate_share_structure(self.buy_targets, self.sell_keeps)


@dataclass(frozen=True)
class StrategyGroupsConfig:
    share_structure: ShareStructure
    groups: dict[str, GroupThresholds]


def _triple(values, label: str) -> tuple[float, float, float]:
    if not isinstance(values, (list, tuple)) or len(values) != 3:
        raise ValueError(f"{label} 须为 3 个数")
    out = []
    for value in values:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"{label} 须为有限数")
        out.append(number)
    return out[0], out[1], out[2]


def _validate_share_structure(
    buy_targets: tuple[float, float, float],
    sell_keeps: tuple[float, float, float],
) -> None:
    t1, t2, t3 = buy_targets
    k1, k2, k3 = sell_keeps
    if not (0 < t1 < t2 < t3):
        raise ValueError("买入目标份数须满足 0 < 一档 < 二档 < 三档")
    if not (t3 > k1 > k2 > k3 >= 0):
        raise ValueError("卖出保留份数须满足 满仓 > 一档 > 二档 > 三档 ≥ 0")


def _validate_thresholds(name: str, buy: tuple[float, float, float], sell: tuple[float, float, float]) -> None:
    b1, b2, b3 = buy
    s1, s2, s3 = sell
    if not (0 < b1 < b2 < b3 <= 20):
        raise ValueError(f"分组 {name} 买入股息须满足 0 < b1 < b2 < b3 ≤ 20")
    if not (0 < s3 < s2 < s1 <= 20):
        raise ValueError(f"分组 {name} 卖出股息须满足 0 < s3 < s2 < s1 ≤ 20")
    if not (s1 < b1):
        raise ValueError(f"分组 {name} 须满足卖出一档 < 买入一档，以留出持有带")


def parse_strategy_groups(raw: dict) -> StrategyGroupsConfig:
    share_raw = raw.get("share_structure") or {}
    buy_targets = _triple(share_raw.get("buy_targets", BUY_TARGETS), "买入目标份数")
    sell_keeps = _triple(share_raw.get("sell_keeps", DEFAULT_SELL_KEEPS), "卖出保留份数")
    share = ShareStructure(buy_targets=buy_targets, sell_keeps=sell_keeps)

    groups: dict[str, GroupThresholds] = {}
    for name, cfg in raw.items():
        if name == "share_structure":
            continue
        if not isinstance(cfg, dict):
            raise ValueError(f"分组 {name} 配置无效")
        buy = _triple(cfg.get("buy"), f"分组 {name} 买入股息")
        sell = _triple(cfg.get("sell"), f"分组 {name} 卖出股息")
        _validate_thresholds(name, buy, sell)
        groups[name] = GroupThresholds(buy=buy, sell=sell)
    groups.setdefault("default", GroupThresholds(buy=DEFAULT_BUY, sell=DEFAULT_SELL))
    _validate_thresholds("default", groups["default"].buy, groups["default"].sell)
    return StrategyGroupsConfig(share_structure=share, groups=groups)


def load_strategy_groups(path: Path) -> StrategyGroupsConfig:
    with path.open(encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        raise ValueError("策略分组配置须为对象")
    return parse_strategy_groups(raw)


def dump_strategy_groups(config: StrategyGroupsConfig) -> dict:
    payload: dict = {
        "share_structure": {
            "buy_targets": [round(x, 4) for x in config.share_structure.buy_targets],
            "sell_keeps": [round(x, 4) for x in config.share_structure.sell_keeps],
        }
    }
    for name, thresholds in config.groups.items():
        payload[name] = {
            "buy": [round(x, 4) for x in thresholds.buy],
            "sell": [round(x, 4) for x in thresholds.sell],
        }
    return payload


def save_strategy_groups(path: Path, config: StrategyGroupsConfig) -> StrategyGroupsConfig:
    # 再校验一遍，避免脏数据落盘
    parsed = parse_strategy_groups(dump_strategy_groups(config))
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(
        json.dumps(dump_strategy_groups(parsed), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    return parsed
