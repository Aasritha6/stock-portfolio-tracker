from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from stock_portfolio_tracker import insights, limits, market

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def app(monkeypatch):
    # Empty values stop load_dotenv from reading real keys out of a local .env file.
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("ANAKIN_API_KEY", "")
    monkeypatch.chdir(ROOT)
    return AppTest.from_file(str(ROOT / "app.py"), default_timeout=30)


def click(app, label):
    next(b for b in app.button if b.label == label).click()
    app.run()


def test_sample_portfolio_works_without_api_keys(app):
    app.run()
    click(app, "Use sample portfolio")
    assert not app.exception
    assert app.metric[0].value == "₹5,01,751"
    click(app, "Check today's news")
    assert not app.exception
    assert "ANAKIN_API_KEY is not set" in app.error[0].value


@pytest.mark.parametrize("csv", [b"Symbol,Qty,Mystery price\nTCS,2,100\n", b"Symbol,Qty,Avg cost,LTP\nTCS,2,,\n"])
def test_file_without_prices_shows_an_error(app, csv):
    app.session_state["file"] = ("x.csv", csv)
    app.run()
    assert not app.exception
    assert len(app.error) == 1


def test_old_alerts_are_cleared_when_the_portfolio_changes(app, monkeypatch):
    monkeypatch.setattr(market, "headlines", lambda own=None: ["Rupee rises"])
    monkeypatch.setattr(insights, "analyse", lambda p, news, own_key=None: {"summary": "old summary", "alerts": []})
    app.session_state["file"] = ("x.csv", b"Symbol,Qty,Avg cost,LTP\nOLD,1,10,12\n")
    app.run()
    click(app, "Check today's news")
    assert "old summary" in [m.value for m in app.markdown]
    click(app, "Use sample portfolio")
    assert "old summary" not in [m.value for m in app.markdown]


def test_sample_stays_selected_after_an_upload(app):
    app.run()
    app.file_uploader[0].set_value(("mine.csv", b"Symbol,Qty,Avg cost,LTP\nMINE,1,10,12\n", "text/csv"))
    app.run()
    assert app.metric[0].value == "₹12"
    click(app, "Use sample portfolio")
    assert app.metric[0].value == "₹5,01,751"
    click(app, "Check today's news")
    assert app.metric[0].value == "₹5,01,751"


def open_with_feeds(app, monkeypatch, reply):
    for name in ("market_breadth", "week52_highs", "ipos"):
        monkeypatch.setattr(market, name, lambda own=None: reply)
    app.run()
    click(app, "Use sample portfolio")
    return [c.value for c in app.caption if "unexpected reply" in c.value]


@pytest.mark.parametrize("reply", ["maintenance", {"data": "maintenance"}, {"data": ["a"]}, {"data": None}, 5],
                         ids=["text", "text inside data", "rows of text", "no data", "number"])
def test_unexpected_market_reply_shows_a_note(app, monkeypatch, reply):
    notes = open_with_feeds(app, monkeypatch, reply)
    assert not app.exception
    assert len(notes) == 3


@pytest.mark.parametrize("reply", [{"data": [{"symbol": "TCS"}]}, [{"symbol": "TCS"}]], ids=["inside data", "plain list"])
def test_market_rows_with_missing_columns_are_shown(app, monkeypatch, reply):
    open_with_feeds(app, monkeypatch, reply)
    assert not app.exception
    assert any("TCS" in str(table.value) for table in app.dataframe if "new_52w_value" in table.value)


def test_ipo_lists_are_shown(app, monkeypatch):
    open_with_feeds(app, monkeypatch, {"data": {"recently_listed": [{"company": "Example IPO"}]}})
    assert not app.exception
    assert "**Recently listed**" in [m.value for m in app.markdown]


def test_page_says_when_keys_are_missing(app):
    app.run()
    click(app, "Use sample portfolio")
    assert "No language model is used" in app.info[0].value


def test_news_check_stops_at_the_limit(app, monkeypatch):
    calls = []
    monkeypatch.setenv("GROQ_API_KEY", "not-a-real-key")
    monkeypatch.setenv("ANAKIN_API_KEY", "not-a-real-key")
    monkeypatch.setattr(market, "call_wire", lambda *args, **kwargs: [])
    monkeypatch.setattr(market, "headlines", lambda own=None: ["Rupee rises"])
    monkeypatch.setattr(insights, "analyse", lambda p, news, own_key=None: calls.append(1) or {"summary": "ok", "alerts": []})
    monkeypatch.setattr(limits, "NEWS", limits.DailyLimits("test", per_visitor=1, total=9))
    app.run()
    click(app, "Use sample portfolio")
    click(app, "Check today's news")
    click(app, "Check today's news")
    assert calls == [1]
    assert "your limit of 1" in app.warning[0].value and "your own key" in app.warning[0].value
    assert "- Rupee rises" in [m.value for m in app.markdown]  # the headlines still show
