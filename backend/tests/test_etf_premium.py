from datetime import date
from unittest.mock import patch

import pytest
from app.database import Base, SessionLocal, engine
from app.models.models import Account, Instrument, PriceSnapshot
from app.services.config import seed_database
from app.services.holdings import get_latest_quotes
from app.services.market_data import (
    QuoteResult,
    _etf_valuation,
    _parse_tencent_iopv,
    _premium_from_price_iopv,
    apply_previous_iopv,
    fetch_cn_price,
    is_cn_etf,
)
from app.services.price_refresh import refresh_all_prices


@pytest.fixture
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        seed_database(session)
        session.commit()
        yield session


def test_is_cn_etf_matches_fund_prefixes_only():
    assert is_cn_etf("159915") is True
    assert is_cn_etf("512890") is True
    assert is_cn_etf("518880") is True
    assert is_cn_etf("563360") is True
    assert is_cn_etf("588000") is True
    assert is_cn_etf("sh513100") is True
    assert is_cn_etf("000001") is False
    assert is_cn_etf("600036") is False
    assert is_cn_etf("601318") is False
    assert is_cn_etf("QQQM") is False


def test_stock_latest_quotes_drop_stored_premium(db):
    account = db.query(Account).filter_by(name="大陆").one()
    stock = Instrument(
        code="600036",
        name="招商银行",
        category="a_share",
        account_id=account.id,
        currency="CNY",
    )
    db.add(stock)
    db.flush()
    db.add(
        PriceSnapshot(
            instrument_id=stock.id,
            price=41,
            iopv=51.45,
            premium_rate=-20.31,
            snapshot_date=date(2026, 9, 22),
        )
    )
    db.commit()

    quote = get_latest_quotes(db)[stock.id]
    assert float(quote["price"]) == 41
    assert quote["iopv"] is None
    assert quote["premium_rate"] is None


def test_refresh_stock_clears_carried_premium(db):
    account = db.query(Account).filter_by(name="大陆").one()
    stock = Instrument(
        code="000001",
        name="平安银行",
        category="a_share",
        account_id=account.id,
        currency="CNY",
    )
    db.add(stock)
    db.flush()
    db.add(
        PriceSnapshot(
            instrument_id=stock.id,
            price=11.5,
            iopv=665515275,
            premium_rate=-100,
            snapshot_date=date.today(),
        )
    )
    db.commit()

    def fake_quote(item):
        if item.code == "000001":
            return QuoteResult(
                price=11.72,
                snapshot_date=date.today(),
                iopv=665515275,
                premium_rate=-100,
            )
        return QuoteResult(price=1.0, snapshot_date=date.today())

    with patch("app.services.price_refresh.fetch_instrument_price", side_effect=fake_quote):
        result = refresh_all_prices(db)

    item = next(row for row in result["items"] if row["instrument_code"] == "000001")
    assert item["success"] is True
    assert item["iopv"] is None
    assert item["premium_rate"] is None
    latest = (
        db.query(PriceSnapshot)
        .filter_by(instrument_id=stock.id)
        .order_by(PriceSnapshot.id.desc())
        .first()
    )
    assert float(latest.price) == 11.72
    assert latest.iopv is None
    assert latest.premium_rate is None


def test_etf_valuation_from_iopv():
    iopv, premium = _etf_valuation({"f441": 1.817, "f191": 0, "f402": 0}, 2.007)
    assert iopv == 1.817
    assert premium == 10.46


def test_etf_valuation_ignores_quoted_premium_without_live_nav():
    iopv, premium = _etf_valuation(
        {"f441": -337768477, "f186": 1.8078, "f191": -3.09, "f402": 3.09},
        2.163,
    )
    assert iopv is None
    assert premium is None


def test_etf_valuation_ignores_zero_placeholders():
    iopv, premium = _etf_valuation({"f441": 0, "f186": "-", "f191": 0, "f402": 0}, 2.012)
    assert iopv is None
    assert premium is None


def test_parse_tencent_iopv_uses_reference_nav():
    parts = [""] * 79
    parts[78] = "1.8384"
    text = 'v_sh513100="' + "~".join(parts) + '";'
    assert _parse_tencent_iopv(text, 2.163) == 1.8384
    assert _premium_from_price_iopv(2.163, 1.8384) == 17.66
    assert _parse_tencent_iopv(text, 0.2) is None


def test_fetch_cn_price_uses_tencent_when_eastmoney_nav_missing(monkeypatch):
    monkeypatch.setattr(
        "app.services.market_data._fetch_cn_eastmoney_ulist",
        lambda code, timeout=10: QuoteResult(price=2.163, snapshot_date=date(2026, 12, 2)),
    )
    def eastmoney_down(code, timeout=10):
        raise RuntimeError("down")

    monkeypatch.setattr("app.services.market_data._fetch_cn_eastmoney", eastmoney_down)
    monkeypatch.setattr(
        "app.services.market_data._fetch_tencent_iopv",
        lambda code, price, timeout=10: 1.8384,
    )
    quote = fetch_cn_price("513100")
    assert quote.iopv == 1.8384
    assert quote.premium_rate == 17.66


def test_fetch_cn_price_keeps_eastmoney_iopv(monkeypatch):
    monkeypatch.setattr(
        "app.services.market_data._fetch_cn_eastmoney_ulist",
        lambda code, timeout=10: QuoteResult(
            price=2.036, snapshot_date=date(2026, 12, 2), iopv=1.7269, premium_rate=17.90
        ),
    )

    def boom(*args, **kwargs):
        raise AssertionError("东财净值有效时不再请求腾讯")

    monkeypatch.setattr("app.services.market_data._fetch_tencent_iopv", boom)
    quote = fetch_cn_price("159501")
    assert quote.iopv == 1.7269
    assert quote.premium_rate == 17.90


def test_apply_previous_iopv_recomputes_with_new_price():
    quote = QuoteResult(price=2.012, snapshot_date=date(2026, 9, 17))
    filled = apply_previous_iopv(quote, 1.817)
    assert filled.iopv == 1.817
    assert filled.premium_rate == round((2.012 - 1.817) / 1.817 * 100, 2)


def test_apply_previous_iopv_drops_premium_without_nav():
    quote = QuoteResult(price=2.163, snapshot_date=date(2026, 12, 2), premium_rate=-3.09)
    filled = apply_previous_iopv(quote, 1.8384)
    assert filled.iopv == 1.8384
    assert filled.premium_rate == 17.66


def test_apply_previous_iopv_skips_implausible_nav():
    quote = QuoteResult(price=1.111, snapshot_date=date(2026, 12, 2), iopv=793488592, premium_rate=-100)
    filled = apply_previous_iopv(quote, 1.1116)
    assert filled.iopv == 1.1116
    assert filled.premium_rate == round((1.111 - 1.1116) / 1.1116 * 100, 2)


def test_latest_quotes_reuse_same_day_iopv(db):
    instrument = db.query(Instrument).filter_by(code="513100").one()
    db.add(
        PriceSnapshot(
            instrument_id=instrument.id,
            price=2.007,
            iopv=1.817,
            premium_rate=10.46,
            snapshot_date=date(2026, 9, 17),
        )
    )
    db.add(
        PriceSnapshot(
            instrument_id=instrument.id,
            price=2.012,
            snapshot_date=date(2026, 9, 17),
        )
    )
    db.commit()

    quote = get_latest_quotes(db)[instrument.id]
    assert float(quote["price"]) == 2.012
    assert quote["iopv"] == 1.817
    assert quote["premium_rate"] == round((2.012 - 1.817) / 1.817 * 100, 2)


def test_refresh_carries_forward_missing_iopv(db):
    instrument = db.query(Instrument).filter_by(code="513100").one()
    db.add(
        PriceSnapshot(
            instrument_id=instrument.id,
            price=2.007,
            iopv=1.817,
            premium_rate=10.46,
            snapshot_date=date.today(),
        )
    )
    db.commit()

    def fake_quote(item):
        if item.code == "513100":
            return QuoteResult(price=2.012, snapshot_date=date.today())
        return QuoteResult(price=1.0, snapshot_date=date.today())

    with patch("app.services.price_refresh.fetch_instrument_price", side_effect=fake_quote):
        result = refresh_all_prices(db)

    item = next(row for row in result["items"] if row["instrument_code"] == "513100")
    assert item["success"] is True
    assert item["iopv"] == 1.817
    assert item["premium_rate"] == round((2.012 - 1.817) / 1.817 * 100, 2)

    latest = (
        db.query(PriceSnapshot)
        .filter_by(instrument_id=instrument.id)
        .order_by(PriceSnapshot.id.desc())
        .first()
    )
    assert float(latest.price) == 2.012
    assert float(latest.iopv) == 1.817
    assert float(latest.premium_rate) == item["premium_rate"]
