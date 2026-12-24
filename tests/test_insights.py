import groq
import httpx
import pytest
from fastapi.testclient import TestClient

from stock_portfolio_tracker import insights, market
from stock_portfolio_tracker.api import app
from stock_portfolio_tracker.parsers import Holding, Portfolio

PORTFOLIO = Portfolio([Holding("INFY", "stock", 1, 100, 120)], "test")


@pytest.fixture
def fake_groq(monkeypatch):
    """Answer every Groq request with one fixed reply, or raise a network error."""
    def set_reply(reply):
        def handler(request):
            if isinstance(reply, Exception):
                raise reply
            return reply
        client = groq.Groq(api_key="test", max_retries=0,
                           http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        monkeypatch.setattr(insights, "Groq", lambda **kw: client)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    return set_reply


def completion(content):
    return httpx.Response(200, json={"id": "1", "object": "chat.completion", "created": 1, "model": "m", "choices": [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}]})


@pytest.mark.parametrize("reply", [
    httpx.ConnectError("no network"),
    httpx.Response(429, json={"error": {"message": "slow down"}}),
    completion("not json"),
    completion("[]"),
    completion(None),
    completion('{"alerts": 5}'),
    httpx.Response(200, json={"id": "1", "choices": []}),
    httpx.Response(200, html="<html>login</html>"),
], ids=["offline", "rate limit", "not json", "wrong shape", "empty", "alerts not a list", "no choices", "web page"])
def test_groq_problems_become_insight_errors(fake_groq, reply):
    fake_groq(reply)
    with pytest.raises(insights.InsightError):
        insights.analyse(PORTFOLIO, ["Rupee rises"])


def test_null_alerts_are_treated_as_none(fake_groq):
    fake_groq(completion('{"summary": "quiet day", "alerts": null}'))
    assert insights.analyse(PORTFOLIO, ["Rupee rises"]) == {"summary": "quiet day", "alerts": []}


def test_api_returns_503_when_groq_is_unavailable(fake_groq, monkeypatch):
    monkeypatch.setattr(market, "headlines", lambda: ["Rupee rises"])
    body = {"holdings": [{"name": "INFY", "quantity": 1, "invested": 100, "current_value": 120}]}
    client = TestClient(app, raise_server_exceptions=False)
    fake_groq(httpx.ConnectError("no network"))
    assert client.post("/api/news-impact", json=body).status_code == 503
    monkeypatch.delenv("GROQ_API_KEY")
    assert client.post("/api/news-impact", json=body).status_code == 503


def test_model_can_be_changed_after_import(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    seen = []

    class FakeGroq:
        def __init__(self, **kw):
            self.chat = self.completions = self

        def create(self, model, **kw):
            seen.append(model)
            raise groq.GroqError("stop here")

    monkeypatch.setattr(insights, "Groq", FakeGroq)
    for value in ("", "my-model"):
        monkeypatch.setenv("GROQ_MODEL", value)
        with pytest.raises(insights.InsightError):
            insights.analyse(PORTFOLIO, ["Rupee rises"])
    assert seen == ["openai/gpt-oss-120b", "my-model"]


def test_empty_answer_has_its_own_message(fake_groq):
    fake_groq(completion(""))
    with pytest.raises(insights.InsightError, match="empty"):
        insights.analyse(PORTFOLIO, ["Rupee rises"])


def test_infinite_headline_number_and_null_text_are_handled(fake_groq):
    fake_groq(completion('{"summary": null, "alerts": ['
                         '{"holding": "INFY", "headline": Infinity, "direction": "mixed", "why": "x"},'
                         '{"holding": "INFY", "headline": 1, "direction": "mixed", "why": null}]}'))
    out = insights.analyse(PORTFOLIO, ["Rupee rises"])
    assert out["summary"] == ""
    assert [a["why"] for a in out["alerts"]] == [""]
