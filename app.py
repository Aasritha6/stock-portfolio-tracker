"""Stock Portfolio Tracker: upload a holdings CSV or CAS statement, see where your money is
concentrated and which of today's headlines touch it.

    streamlit run app.py
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv

from stock_portfolio_tracker import analytics, insights, limits, market
from stock_portfolio_tracker.own_key import own_keys
from stock_portfolio_tracker.parsers import ParseError, PasswordRequired, parse_file

load_dotenv()
st.set_page_config(page_title="Stock Portfolio Tracker", layout="wide")
st.markdown(
    "<style>.block-container{padding-top:1.8rem;max-width:1200px}"
    "[data-testid='stMetricValue']{font-size:1.45rem}</style>",
    unsafe_allow_html=True,
)

GREEN, RED, INK = "#1f7a4d", "#b4433a", "#33415c"


def inr(x: float) -> str:
    """Indian digit grouping: 12,34,567."""
    sign, x = ("-" if x < 0 else ""), abs(round(x))
    s = str(x)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = ",".join([head[max(i - 2, 0):i] for i in range(len(head), 0, -2)][::-1])
        s = f"{head},{tail}"
    return f"{sign}₹{s}"


# ── load ───────────────────────────────────────────────────────────────────────
st.sidebar.markdown("### Stock Portfolio Tracker")
upload = st.sidebar.file_uploader("Holdings CSV or CAS PDF", type=["csv", "pdf"])
password = st.sidebar.text_input("PDF password (often your PAN)", type="password") if upload and upload.name.lower().endswith(".pdf") else ""
use_sample = st.sidebar.button("Use sample portfolio", width="stretch")
st.sidebar.caption("Groww and Zerodha Console give an Excel file: open it and save it as CSV first. "
                   "Files are parsed in memory and not saved to disk.")
keys = own_keys({"Groq": "https://console.groq.com/keys", "Anakin": "https://anakin.io/signup"})
if any(keys.values()):
    # With one own key, this app's keys are not used for the other service either.
    if "own_account" not in st.session_state or st.session_state.own_account.api_key != keys["Anakin"]:
        st.session_state.own_account = market.Account(keys["Anakin"])
    own_account, own_groq_key = st.session_state.own_account, keys["Groq"]
    has_keys = all(keys.values())
else:
    st.session_state.pop("own_account", None)
    own_account, own_groq_key = None, None
    has_keys = bool(os.getenv("GROQ_API_KEY") and os.getenv("ANAKIN_API_KEY"))

previous = st.session_state.get("file")
if use_sample:
    st.session_state.file = ("sample.csv", Path("samples/zerodha_holdings.csv").read_bytes())
elif upload and upload.file_id != st.session_state.get("upload_id"):
    # Only a new upload counts, so the sample is not replaced by an older upload on the next click.
    st.session_state.upload_id = upload.file_id
    st.session_state.file = (upload.name, upload.getvalue())
if st.session_state.get("file") != previous:
    st.session_state.pop("impact", None)  # alerts from the old portfolio no longer apply

if "file" not in st.session_state:
    st.title("Stock Portfolio Tracker")
    st.write(
        "Upload a holdings CSV (Zerodha and Groww style layouts) or a CAMS-style CAS PDF. You'll get "
        "allocation, concentration and P&L per holding, plus which of today's market "
        "headlines are relevant to what you own."
    )
    st.stop()

name, data = st.session_state.file
try:
    portfolio = parse_file(name, data, password)
except PasswordRequired as exc:
    st.warning(str(exc))
    st.stop()
except ParseError as exc:
    st.error(str(exc))
    st.stop()

s = analytics.summary(portfolio)
conc = analytics.concentration(portfolio)
df = pd.DataFrame(portfolio.to_dict()["holdings"]).sort_values("current_value", ascending=False)
df["weight"] = df["current_value"] / df["current_value"].sum() * 100

st.title(portfolio.investor.get("name") or "Your portfolio")
c = st.columns(5)
c[0].metric("Current value", inr(s["value"]))
c[1].metric("Invested", inr(s["invested"]))
c[2].metric("P&L", inr(s["pnl"]), f"{s['pnl_pct']:+.2f}%")
c[3].metric("Holdings", s["holdings"])
c[4].metric("Effective holdings", conc["effective_n"],
            help="10,000 / HHI: how many equal-sized holdings the portfolio behaves like.")

overview, news_tab, market_tab = st.tabs(["Holdings", "News impact", "Market"])

# ── holdings ───────────────────────────────────────────────────────────────────
with overview:
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Where the money is")
        fig = px.bar(df.head(15).iloc[::-1], x="weight", y="name", orientation="h",
                     labels={"weight": "% of portfolio", "name": ""}, color_discrete_sequence=[INK])
        fig.update_layout(height=max(260, 28 * min(len(df), 15)), margin=dict(l=0, r=10, t=10, b=0))
        st.plotly_chart(fig, width="stretch")
    with right:
        st.subheader("Concentration")
        st.markdown(
            f"- Largest holding: **{conc['top_1']}%**\n"
            f"- Top 5: **{conc['top_5']}%**\n"
            f"- HHI: **{conc['hhi']}** ({conc['label']})"
        )
        st.caption("HHI is the sum of squared weights. Under 1,500 is usually called diversified, over 2,500 concentrated.")
        amc = analytics.by_amc(portfolio)
        if amc:
            st.subheader("By fund house")
            st.bar_chart(pd.Series(amc, name="value"), color=INK, height=200)
        mv = analytics.movers(portfolio)
        st.subheader("Best and worst")
        for n, pct in mv["best"]:
            st.markdown(f"<span style='color:{GREEN}'>{pct:+.1f}%</span> {n}", unsafe_allow_html=True)
        for n, pct in mv["worst"]:
            if pct < 0:
                st.markdown(f"<span style='color:{RED}'>{pct:+.1f}%</span> {n}", unsafe_allow_html=True)

    st.subheader("All holdings")
    st.dataframe(
        df[["name", "quantity", "price", "invested", "current_value", "pnl", "pnl_pct", "weight"]],
        hide_index=True, width="stretch",
        column_config={
            "name": "Holding",
            "quantity": st.column_config.NumberColumn("Qty / units", format="%.3f"),
            "price": st.column_config.NumberColumn("LTP / NAV", format="₹%.2f"),
            "invested": st.column_config.NumberColumn("Invested", format="₹%.0f"),
            "current_value": st.column_config.NumberColumn("Value", format="₹%.0f"),
            "pnl": st.column_config.NumberColumn("P&L", format="₹%.0f"),
            "pnl_pct": st.column_config.NumberColumn("P&L %", format="%.2f%%"),
            "weight": st.column_config.ProgressColumn("Weight", format="%.1f%%", min_value=0, max_value=float(df["weight"].max())),
        },
    )

# ── news impact ──────────────────────────────────────────────────────────────
with news_tab:
    st.caption("Today's headlines matched against your largest holdings. Describes exposure, not advice. "
               "This sends the names and weights of your 12 largest holdings to a language model on Groq.")
    if own_account and not has_keys:
        st.info("The news check needs both of your own keys, Groq and Anakin.")
    elif not has_keys:
        st.info("Demo mode: API keys are missing, so live news and market data are off. No language model is used. "
                "You can add your own keys in the sidebar.")
    if st.button("Check today's news", type="primary"):
        st.session_state.pop("impact", None)
        over_limit = ""
        if has_keys and not own_account:
            over_limit = limits.NEWS.take(limits.visitor_id(st.context.headers))
        news = []
        try:
            with st.spinner("Fetching headlines..."):
                news = market.headlines(own_account)
            if over_limit:
                st.warning(f"{over_limit} Until then, no language model is used: these are today's headlines, "
                           "not matched to your holdings. The other tabs still work.")
            else:
                with st.spinner("Reading them against your holdings..."):
                    st.session_state.impact = (news, insights.analyse(portfolio, news, own_key=own_groq_key))
        except (market.MarketDataError, insights.InsightError) as exc:
            if over_limit:
                st.warning(f"{over_limit} The other tabs still work.")
            st.error(f"Couldn't run the analysis: {exc}")
        if "impact" not in st.session_state:
            for h in news:
                st.markdown(f"- {h}")

    if "impact" in st.session_state:
        news, result = st.session_state.impact
        st.write(result["summary"])
        if not result["alerts"]:
            st.caption("None of today's headlines map clearly to your holdings.")
        for a in result["alerts"]:
            color = {"positive": GREEN, "negative": RED}.get(a["direction"], INK)
            with st.container(border=True):
                st.markdown(f"**{a['holding']}** · <span style='color:{color}'>{a['direction']}</span>", unsafe_allow_html=True)
                st.caption(a["headline"])
                st.write(a["why"])
        with st.expander("All headlines"):
            for h in news:
                st.markdown(f"- {h}")

# ── market ─────────────────────────────────────────────────────────────────────
with market_tab:
    def feed(title: str, fn):
        st.subheader(title)
        try:
            with st.spinner(""):
                data = fn(own_account)
        except market.MarketDataError as exc:
            st.caption(f"Unavailable: {exc}")
            return None
        return data

    def table_rows(reply) -> list[dict]:
        """The rows in a feed reply. If the reply has another shape, say so and return no rows."""
        if reply is None:
            return []
        rows = reply.get("data") if isinstance(reply, dict) else reply
        if isinstance(rows, list) and all(isinstance(row, dict) for row in rows):
            return rows
        st.caption("Unavailable: the feed sent an unexpected reply.")
        return []

    a, b = st.columns(2)
    with a:
        rows = table_rows(feed("Market breadth", market.market_breadth))
        if rows:
            r = rows[0]
            st.metric("Nifty 50", str(r.get("current", "n/a")), f"{r.get('change')} ({r.get('change_pct')}%)")
            st.write(f"Advances {r.get('advances')} · Declines {r.get('declines')}")
    with b:
        rows = table_rows(feed("New 52-week highs", market.week52_highs))
        if rows:
            columns = ["symbol", "new_52w_value", "pct_change"]
            st.dataframe(pd.DataFrame(rows).reindex(columns=columns).head(8), hide_index=True)

    ipo = feed("IPOs", market.ipos)
    if isinstance(ipo, dict) and isinstance(ipo.get("data"), dict):
        ipo = ipo["data"]
    lists = (("Open / subscribing", "subscription_status"), ("Recently listed", "recently_listed"))
    if isinstance(ipo, dict) and any(key in ipo for _, key in lists):
        for label, key in lists:
            items = table_rows(ipo.get(key) or [])
            if items:
                st.markdown(f"**{label}**")
                st.dataframe(pd.DataFrame(items).head(10), hide_index=True, width="stretch")
    elif ipo is not None:
        st.caption("Unavailable: the feed sent an unexpected reply.")
