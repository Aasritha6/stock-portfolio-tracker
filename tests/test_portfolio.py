from pathlib import Path

import pytest

from stock_portfolio_tracker import analytics
from stock_portfolio_tracker.insights import clean
from stock_portfolio_tracker.parsers import Holding, ParseError, Portfolio, _parse_cas_text, parse_csv

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "zerodha_holdings.csv"


def test_zerodha_csv():
    p = parse_csv(SAMPLE.read_bytes())
    assert len(p.holdings) == 8
    hdfc = next(h for h in p.holdings if h.name == "HDFCBANK")
    assert hdfc.quantity == 40 and hdfc.invested == 60814.0 and hdfc.current_value == 68512.0
    assert round(hdfc.pnl, 2) == 7698.0


def test_groww_style_csv_without_value_column():
    csv = b"Stock Name,Quantity,Average Price,Current Price\nInfosys,10,1400,1500\nWipro,0,400,450\n"
    p = parse_csv(csv)
    assert [h.name for h in p.holdings] == ["Infosys"]  # zero-quantity rows skipped
    assert p.holdings[0].invested == 14000 and p.holdings[0].current_value == 15000


def test_rupee_symbols_and_commas():
    csv = "Symbol,Qty,Avg Cost,Market Value\nTCS,2,\"₹3,500.00\",\"₹7,200.50\"\n".encode()
    h = parse_csv(csv).holdings[0]
    assert h.invested == 7000 and h.current_value == 7200.5


def test_csv_without_required_columns():
    with pytest.raises(ParseError):
        parse_csv(b"foo,bar\n1,2\n")


def test_cas_text_fallback():
    text = (
        "Name: Asha Rao PAN ABCDE1234F\n"
        "Fund: Mirae Asset Large Cap Fund - Direct Growth | Folio 123\n"
        "Units: 981.234 | NAV: ₹90.82 | Current Value: ₹89,124.40 | Invested: ₹70,000.00\n"
        "Fund: Parag Parikh Flexi Cap Fund | Folio 456\n"
        "Units: 500.000 | NAV: ₹80.00 | Current Value: ₹40,000.00 | Invested: ₹45,000.00\n"
    )
    p = _parse_cas_text(text)
    assert p.investor["name"] == "Asha Rao"
    assert [round(h.current_value) for h in p.holdings] == [89124, 40000]
    assert round(p.holdings[1].pnl_pct, 1) == -11.1


def port(*values):
    return Portfolio([Holding(f"h{i}", "stock", 1, v, v) for i, v in enumerate(values)], "test")


def test_concentration_equal_weights():
    c = analytics.concentration(port(*[100] * 10))
    assert c["hhi"] == 1000 and c["effective_n"] == 10 and c["label"] == "diversified"


def test_concentration_single_big_holding():
    c = analytics.concentration(port(800, 100, 100))
    assert c["top_1"] == 80.0 and c["label"] == "concentrated"


def test_summary_totals():
    s = analytics.summary(parse_csv(SAMPLE.read_bytes()))
    assert s["holdings"] == 8
    assert s["invested"] == 476991.2 and s["value"] == 501750.95


def test_amc_grouping():
    p = Portfolio([
        Holding("Mirae Asset Large Cap Fund", "mf", 1, 10, 30),
        Holding("Mirae Asset Tax Saver Fund", "mf", 1, 10, 20, amc=""),
        Holding("HDFC Flexi Cap Fund", "mf", 1, 10, 10, amc="HDFC Mutual Fund"),
    ], "cas")
    assert analytics.by_amc(p) == {"Mirae Asset": 50, "HDFC Mutual Fund": 10}


def test_llm_alerts_are_checked_against_real_holdings_and_headlines():
    raw = {"summary": "ok", "alerts": [
        {"holding": "infy", "headline": 1, "direction": "negative", "why": "rupee"},
        {"holding": "NOT_OWNED", "headline": 1, "direction": "negative", "why": "x"},
        {"holding": "INFY", "headline": 9, "direction": "positive", "why": "made-up headline"},
        {"holding": "INFY", "headline": 1, "direction": "to the moon", "why": "bad direction"},
    ]}
    out = clean(raw, {"INFY", "TCS"}, ["Rupee strengthens against dollar"])
    assert out["alerts"] == [{"holding": "INFY", "headline": "Rupee strengthens against dollar",
                              "direction": "negative", "why": "rupee"}]


def test_same_fund_in_two_folios_is_added_up():
    p = Portfolio([Holding("F", "mf", 1, 50, 50), Holding("F", "mf", 1, 50, 50), Holding("G", "mf", 1, 100, 100)], "cas")
    assert analytics.weights(p) == {"F": 50, "G": 50}
    c = analytics.concentration(p)
    assert (c["hhi"], c["effective_n"]) == (5000, 2.0)
