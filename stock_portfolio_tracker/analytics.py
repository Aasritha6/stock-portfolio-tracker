"""Portfolio numbers that don't need any API: totals, allocation, concentration."""
from __future__ import annotations

from collections import defaultdict

from stock_portfolio_tracker.parsers import Portfolio


def summary(p: Portfolio) -> dict:
    invested = sum(h.invested for h in p.holdings)
    value = sum(h.current_value for h in p.holdings)
    return {
        "holdings": len(p.holdings),
        "invested": round(invested, 2),
        "value": round(value, 2),
        "pnl": round(value - invested, 2),
        "pnl_pct": round(100 * (value - invested) / invested, 2) if invested else 0.0,
    }


def weights(p: Portfolio) -> dict[str, float]:
    """Share of total current value per holding, in percent. The same name in two folios is added up."""
    total = sum(h.current_value for h in p.holdings)
    if not total:
        return {}
    out: dict[str, float] = defaultdict(float)
    for h in p.holdings:
        out[h.name] += 100 * h.current_value / total
    return dict(out)


def concentration(p: Portfolio) -> dict:
    """
    top_1 / top_5: share of value in the largest 1 / 5 holdings.
    hhi: Herfindahl-Hirschman index, sum of squared weights (0-10,000).
         Below 1,500 is usually called diversified, above 2,500 concentrated.
    effective_n: 10,000 / hhi, i.e. how many equal-sized holdings this behaves like.
    """
    w = sorted(weights(p).values(), reverse=True)
    if not w:
        return {"top_1": 0.0, "top_5": 0.0, "hhi": 0.0, "effective_n": 0.0, "label": "empty"}
    hhi = sum(x * x for x in w)
    label = "diversified" if hhi < 1500 else "moderately concentrated" if hhi < 2500 else "concentrated"
    return {
        "top_1": round(w[0], 1),
        "top_5": round(sum(w[:5]), 1),
        "hhi": round(hhi),
        "effective_n": round(10_000 / hhi, 1),
        "label": label,
    }


def by_amc(p: Portfolio) -> dict[str, float]:
    """Value per fund house. Several funds from one AMC are still one company's risk."""
    out: dict[str, float] = defaultdict(float)
    for h in p.holdings:
        if h.kind == "mf":
            out[h.amc or _guess_amc(h.name)] += h.current_value
    return dict(sorted(out.items(), key=lambda kv: kv[1], reverse=True))


def _guess_amc(scheme_name: str) -> str:
    # Scheme names start with the AMC: "Mirae Asset Large Cap Fund" -> "Mirae Asset"
    words = scheme_name.split()
    return " ".join(words[:2]) if len(words) > 2 else scheme_name


def movers(p: Portfolio, n: int = 3) -> dict:
    ranked = sorted((h for h in p.holdings if h.invested), key=lambda h: h.pnl_pct, reverse=True)
    return {
        "best": [(h.name, round(h.pnl_pct, 1)) for h in ranked[:n]],
        "worst": [(h.name, round(h.pnl_pct, 1)) for h in ranked[::-1][:n]],
    }
