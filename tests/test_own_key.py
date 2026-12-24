"""Visitors with their own API key. The network is replaced by a function that writes down which key
each request carried, so these tests see what a real provider would see."""
import json
import os
from pathlib import Path

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from stock_portfolio_tracker import limits, market

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def network(monkeypatch):
    class Network:
        rejected = set()
        while_waiting = None

    net = Network()
    net.requests = []

    def send(client, request, **kwargs):
        key = request.headers.get("X-API-Key") or request.headers["authorization"].removeprefix("Bearer ")
        net.requests.append((key, request.content.decode()))
        if net.while_waiting and "mc_news" in request.content.decode():
            other_visitor, net.while_waiting = net.while_waiting, None
            other_visitor()
        if key in net.rejected:
            return httpx.Response(401, json={}, request=request)
        if "anakin" in request.url.host:
            return httpx.Response(200, json={"data": {"news": [{"title": f"headline for {key}"}]}}, request=request)
        answer = json.dumps({"summary": f"summary for {key}", "alerts": []})
        return httpx.Response(200, request=request, json={
            "id": "1", "object": "chat.completion", "created": 0, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": answer}}]})

    monkeypatch.setattr(httpx.Client, "send", send)
    monkeypatch.setenv("GROQ_API_KEY", "server-groq-key")
    monkeypatch.setenv("ANAKIN_API_KEY", "server-anakin-key")
    monkeypatch.setattr(limits, "NEWS", limits.DailyLimits("test", per_visitor=0, total=0))
    monkeypatch.setattr(limits, "FEEDS", limits.DailyLimits("test", per_visitor=0, total=0))
    monkeypatch.setattr(market, "SHARED", market.Account())
    monkeypatch.chdir(ROOT)
    return net


def keys_used(network):
    return {key for key, _ in network.requests}


def click(page, label):
    next(b for b in page.button if b.label == label).click().run()
    assert not page.exception


def open_page(groq="", anakin=""):
    page = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    page.text_input(key="own_Groq").set_value(groq)
    page.text_input(key="own_Anakin").set_value(anakin).run()
    click(page, "Use sample portfolio")
    return page


def check_news(page):
    click(page, "Check today's news")


def text(page):
    return " ".join(m.value for m in page.markdown)


def test_two_visitors_at_the_same_time_only_use_their_own_keys(network):
    ann, bob = open_page("ann-groq-key", "ann-anakin-key"), open_page("bob-groq-key", "bob-anakin-key")
    network.while_waiting = lambda: check_news(bob)  # Bob asks while Ann's first request is still open
    check_news(ann)
    assert keys_used(network) == {"ann-groq-key", "ann-anakin-key", "bob-groq-key", "bob-anakin-key"}
    assert "summary for ann-groq-key" in text(ann) and "headline for ann-anakin-key" in text(ann)
    assert "summary for bob-groq-key" in text(bob) and "headline for bob-anakin-key" in text(bob)
    assert "bob" not in text(ann) and "ann-" not in text(bob)
    assert market.SHARED.cache == {}
    assert "a-key" not in repr(market.Account("a-key"))


def test_wrong_keys_give_clear_errors_and_the_server_keys_are_not_used(network, caplog):
    network.rejected = {"ann-groq-key"}
    page = open_page("ann-groq-key", "ann-anakin-key")
    check_news(page)
    assert "Groq rejected the API key" in page.error[0].value
    network.rejected = {"bad-anakin-key"}
    page = open_page("ann-groq-key", "bad-anakin-key")
    check_news(page)
    assert "Anakin rejected the API key" in page.error[0].value
    assert not {key for key in keys_used(network) if key.startswith("server")}
    assert market.SHARED.failures == {}  # other visitors do not see this failure
    assert "bad-anakin-key" not in text(page) + page.error[0].value + caplog.text
    assert "bad-anakin-key" not in os.environ.values()


@pytest.mark.parametrize("own, hint", [(False, "your own keys in the sidebar"), (True, "reached its limit")])
def test_a_busy_model_is_explained_and_the_headlines_still_show(network, monkeypatch, own, hint):
    from stock_portfolio_tracker import insights

    def busy(**kwargs):
        reply = httpx.Response(429, request=httpx.Request("POST", "https://api.groq.com"))
        raise insights.RateLimitError("org_secret", response=reply, body=None)

    monkeypatch.setattr(insights, "Groq", busy)
    monkeypatch.setattr(limits, "NEWS", limits.DailyLimits("test", per_visitor=9, total=9))
    monkeypatch.setattr(limits, "FEEDS", limits.DailyLimits("test", per_visitor=9, total=9))
    page = open_page(*(("ann-groq-key", "ann-anakin-key") if own else ()))
    check_news(page)
    assert hint in page.error[0].value and "org_secret" not in page.error[0].value
    assert "headline for" in text(page)


def test_one_own_key_is_not_completed_with_a_server_key(network):
    page = open_page(groq="ann-groq-key")
    check_news(page)
    assert "needs both of your own keys" in page.info[0].value
    assert "add your Anakin key" in page.error[0].value
    assert keys_used(network) == set()


def test_remove_key_goes_back_to_the_free_tries(network):
    page = open_page("ann-groq-key", "ann-anakin-key")
    click(page, "Remove key")
    assert "own_account" not in page.session_state
    assert "No own key added." in [c.value for c in page.sidebar.caption]
    asked = len(network.requests)
    check_news(page)
    assert "your limit of 0" in page.warning[0].value
    assert len(network.requests) == asked
