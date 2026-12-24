"""Ask the LLM which of today's headlines matter for *these* holdings.

The model gets the headlines and the largest holdings with their weights, and
must answer in a fixed JSON schema. Alerts that name a holding or a headline it
was not given are dropped. The summary and the explanations are not checked.
"""
from __future__ import annotations

import json
import os

from groq import AuthenticationError, Groq, GroqError, RateLimitError

from stock_portfolio_tracker.analytics import weights
from stock_portfolio_tracker.parsers import Portfolio

DEFAULT_MODEL = "openai/gpt-oss-120b"


class InsightError(RuntimeError):
    pass


PROMPT = """You are helping an Indian retail investor read today's market news.

Headlines (numbered):
{headlines}

Their largest holdings (share of portfolio):
{holdings}

For each headline that plausibly affects one of these holdings, say which holding, in
which direction, and why, in one or two sentences. Skip headlines that don't affect any
holding. Don't predict prices and don't give buy/sell advice; describe exposure only.

Reply with JSON only:
{{
  "summary": "2-3 sentences on what today's news means for this portfolio overall",
  "alerts": [
    {{"holding": "exact holding name from the list",
      "headline": <headline number>,
      "direction": "positive" | "negative" | "mixed",
      "why": "short explanation"}}
  ]
}}"""


def analyse(portfolio: Portfolio, news: list[str], top_n: int = 12, own_key: str | None = None) -> dict:
    """own_key is a visitor's Groq key. None means this app's key; "" means the visitor did not add one."""
    key = os.getenv("GROQ_API_KEY") if own_key is None else own_key
    if not key:
        raise InsightError("GROQ_API_KEY is not set" if own_key is None else "add your Groq key in the sidebar too")
    if not news:
        return {"summary": "No headlines available right now.", "alerts": []}

    w = sorted(weights(portfolio).items(), key=lambda kv: kv[1], reverse=True)[:top_n]
    prompt = PROMPT.format(
        headlines="\n".join(f"{i}. {h}" for i, h in enumerate(news, 1)),
        holdings="\n".join(f"- {name} ({pct:.1f}%)" for name, pct in w),
    )
    try:
        resp = Groq(api_key=key, timeout=30).chat.completions.create(
            model=os.getenv("GROQ_MODEL") or DEFAULT_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            response_format={"type": "json_object"},
        )
    except AuthenticationError as exc:
        raise InsightError("Groq rejected the API key") from exc
    except RateLimitError as exc:
        raise InsightError("your Groq key has reached its limit. Try again in a minute" if own_key else
                           "the free model is busy. Try again in a minute, or add your own keys in the sidebar") from exc
    except GroqError as exc:
        raise InsightError(f"the Groq request failed ({type(exc).__name__})") from exc

    try:
        content = resp.choices[0].message.content
    except (AttributeError, IndexError, TypeError) as exc:
        raise InsightError("the Groq reply was not in the expected format") from exc
    if not content:
        raise InsightError("the model returned an empty answer")
    try:
        answer = json.loads(content)
    except ValueError as exc:
        raise InsightError("the model's answer was not valid JSON") from exc
    if not isinstance(answer, dict) or not isinstance(answer.get("alerts") or [], list):
        raise InsightError("the model's answer was not in the expected format")
    return clean(answer, {name for name, _ in w}, news)


def clean(raw: dict, holdings: set[str], news: list[str]) -> dict:
    """Keep only alerts that point at a real holding and a real headline."""
    by_lower = {h.lower(): h for h in holdings}
    alerts = []
    for a in raw.get("alerts") or []:
        if not isinstance(a, dict):
            continue
        holding = by_lower.get(str(a.get("holding", "")).strip().lower())
        try:
            idx = int(a.get("headline"))
        except (TypeError, ValueError, OverflowError):
            continue
        if holding and 1 <= idx <= len(news) and a.get("direction") in ("positive", "negative", "mixed"):
            alerts.append({"holding": holding, "headline": news[idx - 1],
                           "direction": a["direction"], "why": str(a.get("why") or "").strip()})
    return {"summary": str(raw.get("summary") or "").strip(), "alerts": alerts}
