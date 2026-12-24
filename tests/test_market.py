import httpx
import pytest

from stock_portfolio_tracker import market


@pytest.fixture
def wire(monkeypatch):
    """Replace the network with a list of replies, and count the requests."""
    calls = []
    real_client = httpx.Client

    def set_reply(reply):
        def handler(request):
            calls.append(request.url.path)
            if isinstance(reply, Exception):
                raise reply
            return reply
        monkeypatch.setattr(market.httpx, "Client",
                            lambda **kw: real_client(transport=httpx.MockTransport(handler)))
        return calls

    monkeypatch.setenv("ANAKIN_API_KEY", "test")
    monkeypatch.setattr(market, "_cache", {})
    monkeypatch.setattr(market, "_failures", {}, raising=False)
    return set_reply


@pytest.mark.parametrize("reply", [
    httpx.ConnectError("no network"),
    httpx.ReadTimeout("slow"),
    httpx.Response(200, text="<html>not json</html>"),
    httpx.Response(200, json=["unexpected"]),
    httpx.Response(503),
], ids=["offline", "timeout", "not json", "wrong shape", "http 503"])
def test_network_problems_become_market_data_errors(wire, reply):
    wire(reply)
    with pytest.raises(market.MarketDataError):
        market.ipos()


def test_failed_feed_is_not_retried_until_the_short_expiry(wire, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(market.time, "time", lambda: now[0])
    calls = wire(httpx.ConnectError("no network"))
    for _ in range(3):
        with pytest.raises(market.MarketDataError):
            market.ipos()
    assert len(calls) == 1

    wire(httpx.Response(200, json={"data": {"ok": 1}}))
    now[0] += 61
    assert market.ipos() == {"ok": 1}


def test_good_result_is_cached(wire):
    calls = wire(httpx.Response(200, json={"data": {"ok": 1}}))
    assert market.ipos() == market.ipos() == {"ok": 1}
    assert len(calls) == 1


def test_polls_until_the_job_is_completed(wire, monkeypatch):
    monkeypatch.setattr(market.time, "sleep", lambda s: None)
    calls = wire(httpx.Response(200, json={"poll_url": "/job/1", "status": "completed", "data": {"data": [1]}}))
    assert market.ipos() == [1]
    assert calls == ["/v1/wire/task", "/job/1"]


def test_headlines_reads_titles(wire):
    wire(httpx.Response(200, json={"data": {"news": [{"title": "A"}, {"headline": "B"}, {}]}}))
    assert market.headlines() == ["A", "B"]


def test_headlines_with_an_unexpected_reply(wire):
    wire(httpx.Response(200, json={"data": "maintenance"}))
    with pytest.raises(market.MarketDataError):
        market.headlines()
