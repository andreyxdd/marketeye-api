"""Independent contract fixtures for StockBounce v2 screening semantics."""

import pytest

from services.stock_bounce.semantics_v2 import evaluate_v2


def _row(ticker, *, universes, high=111.0, previous_high=110.0, close=105.0):
    return {
        "ticker": ticker,
        "open": 100.0,
        "high": high,
        "close": close,
        "volume": 1234,
        "previous_all_time_high": previous_high,
        "universes": list(universes),
    }


def _snapshot(rows):
    return {
        "schema_version": 2,
        "market": "US",
        "date": "2024-03-05",
        "max_lookback": 20,
        "rows": rows,
        "coverage": {
            universe: {
                "status": "exact",
                "universe_provenance": "fixture_universe",
                "exclusions_count": 0,
            }
            for universe in ("whole_market", "macd_history")
        },
    }


def _bar(ticker, day, open_price, close_price):
    return {
        "ticker": ticker,
        "date": day,
        "open": open_price,
        "close": close_price,
    }


def test_evaluate_v2_uses_signed_t_minus_one_window_and_independent_top_lists():
    snapshot = _snapshot(
        [
            _row("BOTH", universes=("whole_market", "macd_history")),
            _row("MARKET", universes=("whole_market",), close=104.0),
            _row("MACD", universes=("macd_history",), close=103.0),
            _row("TIE", universes=("whole_market", "macd_history"), high=110.0),
            _row("FLAT", universes=("whole_market",), close=100.0),
        ]
    )
    bars = []
    for ticker in ("BOTH", "MARKET", "MACD", "TIE", "FLAT"):
        bars.extend(
            [
                _bar(ticker, "2024-03-01", 100.0, 99.0),
                _bar(ticker, "2024-03-04", 98.0, 90.0),
            ]
        )

    result = evaluate_v2(snapshot, bars, lookback=2)

    assert result["schema_version"] == 2
    assert result["lookback"] == 2
    assert [row["ticker"] for row in result["whole_market"]["rows"]] == [
        "BOTH",
        "MARKET",
    ]
    assert [row["ticker"] for row in result["macd_history"]["rows"]] == [
        "BOTH",
        "MACD",
    ]
    row = result["whole_market"]["rows"][0]
    assert row["lookback_change_pct"] == pytest.approx(-10.0)
    assert row["open_close_change_pct"] == pytest.approx(5.0)
    assert row["high"] == 111.0
    assert row["previous_all_time_high"] == 110.0


def test_lookback_one_is_previous_session_open_to_close_not_cumulative_change():
    snapshot = _snapshot([_row("ABC", universes=("whole_market",))])
    bars = [
        _bar("ABC", "2024-03-01", 500.0, 400.0),
        _bar("ABC", "2024-03-04", 100.0, 95.0),
    ]

    result = evaluate_v2(snapshot, bars, lookback=1)

    assert result["whole_market"]["rows"][0]["lookback_change_pct"] == -5.0


def test_decline_positive_day_and_strict_new_high_filters_precede_ranking():
    rows = [
        _row("SLOW", universes=("whole_market",), close=101.0),
        _row("FAST", universes=("whole_market",), close=110.0),
        _row("TIEDHIGH", universes=("whole_market",), high=110.0, close=120.0),
        _row("NOTNEW", universes=("whole_market",), high=109.0, close=130.0),
    ]
    bars = []
    for ticker in ("SLOW", "FAST", "TIEDHIGH", "NOTNEW"):
        bars.extend(
            [
                _bar(ticker, "2024-03-04", 100.0, 95.0),
            ]
        )
    bars.append(_bar("NOTNEW", "2024-03-04", 100.0, 95.0))

    result = evaluate_v2(_snapshot(rows), bars, lookback=1)

    assert [row["ticker"] for row in result["whole_market"]["rows"]] == [
        "FAST",
        "SLOW",
    ]


def test_nonnegative_lookback_and_missing_bars_are_excluded_without_partial_periods():
    rows = [
        _row("NOBARS", universes=("whole_market",)),
        _row("RISE", universes=("whole_market",)),
        _row("GOOD", universes=("whole_market",)),
    ]
    bars = [
        _bar("RISE", "2024-03-04", 100.0, 100.0),
        _bar("GOOD", "2024-03-04", 100.0, 99.0),
    ]

    result = evaluate_v2(_snapshot(rows), bars, lookback=1)

    assert [row["ticker"] for row in result["whole_market"]["rows"]] == ["GOOD"]
    assert result["whole_market"]["coverage"]["exclusions_count"] == 1
    assert result["macd_history"]["coverage"]["exclusions_count"] == 0


def test_legacy_snapshot_without_unseeded_count_preserves_unknown_coverage():
    result = evaluate_v2(_snapshot([]), [], lookback=1)

    assert result["whole_market"]["coverage"]["unseeded_count"] is None
    assert result["macd_history"]["coverage"]["unseeded_count"] is None


def test_evaluate_v2_omits_candidates_without_query_and_filters_with_query():
    rows = [
        _row("AB_QUAL", universes=("whole_market", "macd_history"), close=105.0, high=111.0),
        _row("AB_NO_DROP", universes=("whole_market",), close=106.0, high=112.0),
        _row("AB_RED_DAY", universes=("whole_market",), close=99.0, high=112.0),
        _row("AB_NO_ATH", universes=("whole_market",), close=107.0, high=110.0),
        _row("AB_MULTI_FAIL", universes=("whole_market",), close=98.0, high=109.0),
        _row("AB_NO_BARS", universes=("whole_market",), close=108.0, high=115.0),
        _row("OTHER_QUAL", universes=("whole_market",), close=109.0, high=115.0),
    ]
    bars = [
        _bar("AB_QUAL", "2024-03-04", 100.0, 95.0),
        _bar("AB_NO_DROP", "2024-03-04", 100.0, 102.0),
        _bar("AB_RED_DAY", "2024-03-04", 100.0, 95.0),
        _bar("AB_NO_ATH", "2024-03-04", 100.0, 95.0),
        _bar("AB_MULTI_FAIL", "2024-03-04", 100.0, 105.0),
        _bar("OTHER_QUAL", "2024-03-04", 100.0, 95.0),
    ]

    default_result = evaluate_v2(_snapshot(rows), bars, lookback=1)
    assert [row["ticker"] for row in default_result["whole_market"]["rows"]] == [
        "OTHER_QUAL",
        "AB_QUAL",
    ]
    assert default_result["whole_market"]["candidates"] == []
    assert default_result["macd_history"]["candidates"] == []
    assert default_result["whole_market"]["coverage"]["exclusions_count"] == 1
    assert "qualifies" not in default_result["whole_market"]["rows"][0]
    assert "failed_checks" not in default_result["whole_market"]["rows"][0]

    blank_result = evaluate_v2(_snapshot(rows), bars, lookback=1, query="   ")
    assert blank_result["whole_market"]["candidates"] == []

    searched = evaluate_v2(_snapshot(rows), bars, lookback=1, query=" ab ")
    assert searched["whole_market"]["coverage"] == default_result["whole_market"]["coverage"]
    assert [row["ticker"] for row in searched["whole_market"]["rows"]] == [
        "OTHER_QUAL",
        "AB_QUAL",
    ]

    candidates = {
        row["ticker"]: row for row in searched["whole_market"]["candidates"]
    }
    assert set(candidates) == {
        "AB_QUAL",
        "AB_NO_DROP",
        "AB_RED_DAY",
        "AB_NO_ATH",
        "AB_MULTI_FAIL",
        "AB_NO_BARS",
    }
    assert candidates["AB_QUAL"]["qualifies"] is True
    assert candidates["AB_QUAL"]["failed_checks"] == []
    assert candidates["AB_QUAL"]["rank"] == 2
    assert candidates["AB_NO_DROP"]["qualifies"] is False
    assert candidates["AB_NO_DROP"]["failed_checks"] == ["lookback_negative"]
    assert candidates["AB_NO_DROP"]["rank"] is None
    assert candidates["AB_RED_DAY"]["qualifies"] is False
    assert candidates["AB_RED_DAY"]["failed_checks"] == ["open_close_positive"]
    assert candidates["AB_NO_ATH"]["qualifies"] is False
    assert candidates["AB_NO_ATH"]["failed_checks"] == ["ath_broken"]
    assert candidates["AB_MULTI_FAIL"]["qualifies"] is False
    assert candidates["AB_MULTI_FAIL"]["failed_checks"] == [
        "lookback_negative",
        "open_close_positive",
        "ath_broken",
    ]
    assert candidates["AB_NO_BARS"]["qualifies"] is False
    assert candidates["AB_NO_BARS"]["failed_checks"] == ["missing_history"]
    assert candidates["AB_NO_BARS"]["lookback_change_pct"] is None
    assert candidates["AB_NO_BARS"]["open_close_change_pct"] == pytest.approx(8.0)

    assert [row["ticker"] for row in searched["macd_history"]["candidates"]] == ["AB_QUAL"]
    assert searched["macd_history"]["candidates"][0]["rank"] == 1


def test_evaluate_v2_does_not_cap_matching_candidates_while_rows_stays_at_twenty():
    rows = [
        _row(f"T{index:03d}", universes=("whole_market",), close=101.0 + index * 0.1)
        for index in range(25)
    ]
    bars = [_bar(f"T{index:03d}", "2024-03-04", 100.0, 95.0) for index in range(25)]

    default_result = evaluate_v2(_snapshot(rows), bars, lookback=1)
    assert len(default_result["whole_market"]["rows"]) == 20
    assert default_result["whole_market"]["candidates"] == []

    searched = evaluate_v2(_snapshot(rows), bars, lookback=1, query="t")
    assert len(searched["whole_market"]["rows"]) == 20
    assert len(searched["whole_market"]["candidates"]) == 25
    assert [c["rank"] for c in searched["whole_market"]["candidates"][:20]] == list(
        range(1, 21)
    )
    assert [c["rank"] for c in searched["whole_market"]["candidates"][20:]] == [None] * 5


def test_evaluate_v2_ath_threshold_pct_and_distance():
    rows = [
        _row("T_ABOVE", universes=("whole_market",), close=105.0, high=110.0, previous_high=100.0),
        _row("T_EXACT", universes=("whole_market",), close=104.0, high=100.0, previous_high=100.0),
        _row("T_NEAR5", universes=("whole_market",), close=103.0, high=95.0, previous_high=100.0),
        _row("T_FAR", universes=("whole_market",), close=102.0, high=89.0, previous_high=100.0),
        _row("T_ZERO_ATH", universes=("whole_market",), close=101.0, high=10.0, previous_high=0.0),
    ]
    bars = [_bar(r["ticker"], "2024-03-04", 100.0, 95.0) for r in rows]

    strict = evaluate_v2(_snapshot(rows), bars, lookback=1, ath_threshold_pct=0.0)
    assert strict["ath_threshold_pct"] == 0.0
    assert [r["ticker"] for r in strict["whole_market"]["rows"]] == ["T_ABOVE", "T_ZERO_ATH"]

    within5 = evaluate_v2(
        _snapshot(rows), bars, lookback=1, ath_threshold_pct=5.0, query="T_"
    )
    assert within5["ath_threshold_pct"] == 5.0
    assert [r["ticker"] for r in within5["whole_market"]["rows"]] == [
        "T_ABOVE",
        "T_EXACT",
        "T_NEAR5",
        "T_ZERO_ATH",
    ]
    by_ticker = {c["ticker"]: c for c in within5["whole_market"]["candidates"]}
    assert by_ticker["T_ABOVE"]["ath_distance_pct"] == pytest.approx(10.0)
    assert by_ticker["T_NEAR5"]["ath_distance_pct"] == pytest.approx(-5.0)
    assert by_ticker["T_NEAR5"]["qualifies"] is True
    assert by_ticker["T_NEAR5"]["rank"] == 3
    assert by_ticker["T_FAR"]["failed_checks"] == ["ath_broken"]
    assert by_ticker["T_FAR"]["rank"] is None
    assert by_ticker["T_ZERO_ATH"]["ath_distance_pct"] is None

    for bad in (-1.0, 101.0, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="ath_threshold_pct"):
            evaluate_v2(_snapshot(rows), bars, lookback=1, ath_threshold_pct=bad)
