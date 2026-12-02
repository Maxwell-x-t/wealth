from datetime import date

import httpx

from app.services import index_history as history


def _reset_quote_cache():
    history._VIX_QUOTE = None


def _cnbc_down(monkeypatch, message="down"):
    def fake_cnbc(timeout=8.0):
        raise RuntimeError(message)

    monkeypatch.setattr(history, "_fetch_cnbc_vix", fake_cnbc)


def test_cnbc_quote_is_preferred(monkeypatch):
    _reset_quote_cache()
    calls = {"cnbc": 0, "cboe": 0}

    def fake_cnbc(timeout=8.0):
        calls["cnbc"] += 1
        return 36.2, date(2026, 11, 23), "11/23/26 10:15 AM EST"

    def fake_cboe(timeout=20.0):
        calls["cboe"] += 1
        return {}

    monkeypatch.setattr(history, "_fetch_cnbc_vix", fake_cnbc)
    monkeypatch.setattr(history, "_fetch_cboe_vix_daily", fake_cboe)

    first = history.resolve_latest_vix(date(2026, 11, 23), timeout=1)
    second = history.resolve_latest_vix(date(2026, 11, 23), timeout=1)

    assert first == (36.2, date(2026, 11, 23), "cnbc", None, "11/23/26 10:15 AM EST")
    assert second == first
    assert calls == {"cnbc": 1, "cboe": 0}


def test_cnbc_retries_transport_error_then_succeeds(monkeypatch):
    _reset_quote_cache()
    calls = {"n": 0}

    def fake_get(timeout=8.0):
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.ReadError("EOF occurred in violation of protocol")
        return {
            "FormattedQuoteResult": {
                "FormattedQuote": [{
                    "last": "19.26",
                    "last_time": "2026-12-01",
                    "last_timedate": "12/01/26 EST",
                }]
            }
        }

    monkeypatch.setattr(history, "_cnbc_get", fake_get)
    monkeypatch.setattr(history.time, "sleep", lambda seconds: None)

    level, session_day, source, error, quoted_at = history.resolve_latest_vix(date(2026, 12, 2), timeout=1)

    assert calls["n"] == 3
    assert (level, session_day, source, error, quoted_at) == (
        19.26,
        date(2026, 12, 1),
        "cnbc",
        None,
        "12/01/26 EST",
    )


def test_stale_local_vix_uses_cboe_close(monkeypatch):
    _reset_quote_cache()
    _cnbc_down(monkeypatch)
    saved = {}

    monkeypatch.setattr(
        history,
        "_load_bundled_daily_series",
        lambda symbol: {date(2026, 11, 10): 19.46},
    )

    def fake_fetch(timeout=20.0):
        return {
            date(2026, 11, 10): 19.46,
            date(2026, 11, 20): 35.89,
        }

    monkeypatch.setattr(history, "_fetch_cboe_vix_daily", fake_fetch)
    monkeypatch.setattr(history, "_save_bundled_daily_series", lambda symbol, series: saved.update(series=series))
    monkeypatch.setattr(history, "_merge_vix_monthly_from_daily", lambda series: saved.update(monthly=True))

    level, session_day, source, error, quoted_at = history.resolve_latest_vix(date(2026, 11, 23), timeout=1)

    assert (level, session_day, source, quoted_at) == (35.89, date(2026, 11, 20), "cboe", "2026-11-20")
    assert error.startswith("CNBC 失败")
    assert saved["series"][date(2026, 11, 20)] == 35.89
    assert saved["monthly"] is True


def test_fresh_local_daily_skips_cboe(monkeypatch):
    _reset_quote_cache()
    _cnbc_down(monkeypatch)
    called = {"fetch": 0}

    monkeypatch.setattr(
        history,
        "_load_bundled_daily_series",
        lambda symbol: {date(2026, 11, 20): 35.89},
    )

    def fake_fetch(timeout=20.0):
        called["fetch"] += 1
        return {}

    monkeypatch.setattr(history, "_fetch_cboe_vix_daily", fake_fetch)

    level, session_day, source, error, quoted_at = history.resolve_latest_vix(date(2026, 11, 23), timeout=1)

    assert (level, session_day, source, quoted_at) == (35.89, date(2026, 11, 20), "local_daily", "2026-11-20")
    assert error is None
    assert called["fetch"] == 0


def test_cboe_failure_keeps_local_daily(monkeypatch):
    _reset_quote_cache()
    _cnbc_down(monkeypatch)

    monkeypatch.setattr(
        history,
        "_load_bundled_daily_series",
        lambda symbol: {date(2026, 11, 10): 19.46},
    )

    def fake_fetch(timeout=20.0):
        raise RuntimeError("down")

    monkeypatch.setattr(history, "_fetch_cboe_vix_daily", fake_fetch)
    monkeypatch.setattr(
        history,
        "_load_bundled_series",
        lambda symbol: {(2026, 11): 99.0},
    )

    level, session_day, source, error, quoted_at = history.resolve_latest_vix(date(2026, 11, 23), timeout=1)

    assert level == 19.46
    assert session_day == date(2026, 11, 10)
    assert source == "local_daily"
    assert quoted_at == "2026-11-10"
    assert "CNBC 失败" in error
    assert "CBOE 失败" in error


def test_no_daily_falls_back_to_monthly(monkeypatch):
    _reset_quote_cache()
    _cnbc_down(monkeypatch)

    monkeypatch.setattr(history, "_load_bundled_daily_series", lambda symbol: {})

    def fake_fetch(timeout=20.0):
        raise RuntimeError("down")

    monkeypatch.setattr(history, "_fetch_cboe_vix_daily", fake_fetch)
    monkeypatch.setattr(
        history,
        "_load_bundled_series",
        lambda symbol: {(2026, 10): 16.34},
    )

    level, session_day, source, error, quoted_at = history.resolve_latest_vix(date(2026, 11, 23), timeout=1)

    assert level == 16.34
    assert session_day == date(2026, 10, 31)
    assert source == "local_monthly"
    assert quoted_at == "2026-10"
    assert "CNBC 失败" in error
