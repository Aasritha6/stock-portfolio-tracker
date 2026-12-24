"""REST API over the same functions the Streamlit app uses.

    uvicorn stock_portfolio_tracker.api:app --port 8000
"""
from __future__ import annotations

import os

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from stock_portfolio_tracker import analytics, insights, market
from stock_portfolio_tracker.parsers import Holding, ParseError, PasswordRequired, Portfolio, parse_file

load_dotenv()

app = FastAPI(title="Stock Portfolio Tracker API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:8501").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


def report(p: Portfolio) -> dict:
    return {
        **p.to_dict(),
        "summary": analytics.summary(p),
        "concentration": analytics.concentration(p),
        "by_amc": analytics.by_amc(p),
        "movers": analytics.movers(p),
    }


@app.get("/api/health")
def health():
    return {"ok": True, "groq": bool(os.getenv("GROQ_API_KEY")), "anakin": bool(os.getenv("ANAKIN_API_KEY"))}


@app.post("/api/portfolio")
async def upload(file: UploadFile = File(...), password: str = Form("")):
    try:
        return report(parse_file(file.filename or "", await file.read(), password))
    except PasswordRequired as exc:
        raise HTTPException(401, str(exc)) from exc
    except ParseError as exc:
        raise HTTPException(400, str(exc)) from exc


class HoldingIn(BaseModel):
    name: str
    kind: str = "stock"
    quantity: float
    invested: float
    current_value: float


class PortfolioIn(BaseModel):
    holdings: list[HoldingIn]


@app.post("/api/news-impact")
def news_impact(body: PortfolioIn):
    try:
        news = market.headlines()
    except market.MarketDataError as exc:
        raise HTTPException(503, f"news unavailable: {exc}") from exc
    p = Portfolio([Holding(**h.model_dump()) for h in body.holdings], source="api")
    try:
        return {"headlines": news, **insights.analyse(p, news)}
    except insights.InsightError as exc:
        raise HTTPException(503, f"analysis unavailable: {exc}") from exc


MARKET = {
    "ipos": market.ipos,
    "breadth": market.market_breadth,
    "52w-highs": market.week52_highs,
    "forex": market.forex_reserves,
}


@app.get("/api/market/{name}")
def market_data(name: str):
    if name not in MARKET:
        raise HTTPException(404, f"unknown feed, try one of {list(MARKET)}")
    try:
        return MARKET[name]()
    except market.MarketDataError as exc:
        raise HTTPException(503, str(exc)) from exc
