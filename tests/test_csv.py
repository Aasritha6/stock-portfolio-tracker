from pathlib import Path

import pytest

from stock_portfolio_tracker import analytics
from stock_portfolio_tracker.parsers import ParseError, parse_csv, parse_file

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


@pytest.mark.parametrize("filename, count, invested, value", [
    ("zerodha_holdings.csv", 8, 476991.20, 501750.95),
    ("zerodha_console_holdings.csv", 2, 47000.00, 52000.20),
    ("groww_holdings.csv", 3, 96500.00, 101800.00),
])
def test_sample_file_for_each_layout(filename, count, invested, value):
    s = analytics.summary(parse_csv((SAMPLES / filename).read_bytes()))
    assert (s["holdings"], s["invested"], s["value"]) == (count, invested, value)


def test_average_buy_price_is_used_as_the_cost():
    csv = b"Stock Name,Quantity,Average buy price,Closing price\nExample Ltd,10,100,120\n"
    h = parse_csv(csv).holdings[0]
    assert (h.invested, h.current_value) == (1000, 1200)


@pytest.mark.parametrize("header, missing", [
    ("Symbol,Qty,Mystery price", "cost"),
    ("Symbol,Qty,LTP", "cost"),
    ("Symbol,Qty,Avg. cost", "current price"),
])
def test_missing_price_column_is_an_error_that_lists_the_columns(header, missing):
    row = ",".join(["TCS", "2", "100"][:header.count(",") + 1])
    with pytest.raises(ParseError, match=missing) as exc:
        parse_csv(f"{header}\n{row}\n".encode())
    assert header.split(",")[-1] in str(exc.value)


def test_all_prices_blank_is_an_error():
    with pytest.raises(ParseError, match="zero"):
        parse_csv(b"Symbol,Qty,Avg cost,LTP\nTCS,2,,\n")


def test_title_rows_with_fewer_columns_than_the_table():
    csv = b"My holdings\nAs on,01-01-2026\n\nSymbol,Qty,Avg cost,LTP\nTCS,2,100,110\n"
    assert parse_csv(csv).holdings[0].current_value == 220


@pytest.mark.parametrize("text, expected", [("Rs. 1,200.50", 1200.5), ("1.2e+05", 120000), ("₹90", 90)])
def test_number_styles(text, expected):
    h = parse_csv(f'Symbol,Qty,Avg cost,LTP\nTCS,1,"{text}",1\n'.encode()).holdings[0]
    assert h.invested == expected


@pytest.mark.parametrize("data", [b"", b"\n\n", b"Symbol,Qty,Avg cost,LTP\nTCS,1,1-2,5\n", b"x" * 200_000],
                         ids=["empty", "blank lines", "bad number", "huge cell"])
def test_bad_csv_is_a_parse_error(data):
    with pytest.raises(ParseError):
        parse_csv(data)


def test_short_footer_row_is_skipped():
    csv = b"No,Symbol,Qty,Avg cost,LTP\n1,TCS,2,100,110\nEnd of report\n"
    assert len(parse_csv(csv).holdings) == 1


def test_excel_file_gets_a_useful_message():
    with pytest.raises(ParseError, match="save it as CSV"):
        parse_file("holdings.xlsx", b"PK\x03\x04")


@pytest.mark.parametrize("label", ["Total", "TOTAL:", "Grand Total"])
def test_totals_row_is_not_a_holding(label):
    csv = f"Symbol,Qty,Avg cost,LTP\nTCS,1,10,12\nINFY,2,10,12\n{label},3,30,36\n".encode()
    assert [h.name for h in parse_csv(csv).holdings] == ["TCS", "INFY"]


@pytest.mark.parametrize("rows", ["TCS,1e400,10,12", "TCS,1,10,1e400", "TCS,1,-10,12", "TCS,1,10,-12\nINFY,1,10,12"],
                         ids=["huge quantity", "huge price", "negative cost", "negative price"])
def test_impossible_numbers_are_an_error(rows):
    with pytest.raises(ParseError, match="TCS"):
        parse_file("x.csv", f"Symbol,Qty,Avg cost,LTP\n{rows}\n".encode())
