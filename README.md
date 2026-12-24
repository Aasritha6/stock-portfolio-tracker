# Stock Portfolio Tracker

A portfolio tracker for Indian investors: upload a broker holdings CSV or a mutual fund CAS PDF
and see where your money is, how concentrated it is, and which of today's headlines touch it.

**[Live demo](https://stock-portfolio-tracker-ubjy.onrender.com)** · [Portfolio](https://portfolio-coral-two-53.vercel.app)

[![tests](https://github.com/Aasritha6/stock-portfolio-tracker/actions/workflows/tests.yml/badge.svg)](https://github.com/Aasritha6/stock-portfolio-tracker/actions/workflows/tests.yml)

![Holdings tab with the made-up sample portfolio](docs/holdings.png)

*Holdings tab with the made-up sample portfolio.*

![News impact tab: today's headlines matched to holdings](docs/news.png)

*News impact tab in the live demo, with real headlines and a real model (`openai/gpt-oss-120b` on Groq).*

## Try it in a minute

The demo runs on a free server, so the first load can take a minute.

1. Click "Use sample portfolio" in the sidebar.
2. Open "News impact" and press "Check today's news".
3. Open "Market" for Nifty breadth, 52-week highs and IPOs.

## What it does

- Reads holdings CSVs with different column names and with title rows above the table.
- Reads CAMS-style CAS PDFs, including password-protected ones (tested on a generated PDF only).
- Shows weight and P&L per holding, concentration, and mutual fund exposure per fund house.
- With API keys, asks an LLM which of today's headlines relate to your holdings, and shows a
  market tab (Nifty breadth, 52-week highs, IPOs).
- Offers the same functions as a REST API.

## Use your own key

Nobody needs a key to try the live demo. After the free news checks,
the News impact tab still lists today's headlines, without matching them to your holdings. To carry on with the real model, open "Use your own
key" in the sidebar and add your own Groq and Anakin keys. The demo's limits then don't apply, and its own key is
never used for you, even if yours fails.

Your key is kept only in your browser session's memory on the server. It is passed along as a function
argument (`stock_portfolio_tracker/own_key.py`), and never put in a global variable, an environment variable, a shared
cache, a log or a file. A test lets two visitors use the app at the same time and checks which key every
request carried.

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env
streamlit run app.py
```

Then click "Use sample portfolio", or upload a file from `samples/`. The Holdings tab needs no API
key. The News impact tab needs `GROQ_API_KEY` and `ANAKIN_API_KEY` in `.env`, and the Market tab
needs `ANAKIN_API_KEY`; without them, those tabs show a message saying which key is missing. Free news checks are limited per visitor and per
day (`stock_portfolio_tracker/limits.py`).

Tests: `pytest -q` (no keys or network needed).
REST API: `uvicorn stock_portfolio_tracker.api:app --port 8000`, then open http://localhost:8000/docs.
Docker: `docker compose up --build`, then open http://localhost:8501.

## Results

Output for the sample files, which are all made up (see [samples/README.md](samples/README.md)).
The holdings count, invested and current value are checked in `tests/test_csv.py`.

| Sample file | Holdings | Invested | Current value | P&L | HHI | Effective holdings |
|---|---|---|---|---|---|---|
| `zerodha_holdings.csv` | 8 | ₹4,76,991 | ₹5,01,751 | +5.19% | 1382 | 7.2 |
| `zerodha_console_holdings.csv` | 2 | ₹47,000 | ₹52,000 | +10.64% | 5030 | 2.0 |
| `groww_holdings.csv` | 3 | ₹96,500 | ₹1,01,800 | +5.49% | 4947 | 2.0 |

## How it works

| File | Job |
|---|---|
| `app.py` | Streamlit page |
| `stock_portfolio_tracker/parsers.py` | CSV or PDF to a `Portfolio` |
| `stock_portfolio_tracker/analytics.py` | totals, weights, concentration, fund house totals, best and worst |
| `stock_portfolio_tracker/insights.py` | matches headlines to holdings through Groq and checks the answer |
| `stock_portfolio_tracker/market.py` | Anakin Wire client with polling, a timeout and a cache |
| `stock_portfolio_tracker/api.py` | FastAPI routes |

**CSV.** The header is the first line that has both a name column and a quantity column. Column names
are matched against a list of known names. If there is no cost column or no current price column,
you get an error listing the columns found, not a portfolio full of zeros.

**PDF.** [casparser](https://github.com/codereverser/casparser) reads the statement. If it can't, a
simpler backup looks for `Fund: ... Units ... NAV ... Current Value ... Invested` in the text.
Both use the password you typed. A damaged PDF gives a clear error (HTTP 400 in the API).

**Concentration.** The Herfindahl-Hirschman index (HHI) is the sum of squared weights. Under 1,500 is
usually called diversified and over 2,500 concentrated. Effective holdings is 10,000 / HHI.

**News impact.** The LLM (`openai/gpt-oss-120b` on Groq by default, changed with `GROQ_MODEL`) must answer
in JSON. An empty or malformed answer is shown as an error. Alerts that name a holding you don't own, or a headline
number that wasn't in the list, are dropped. The summary and the
explanations are not checked, so they can still be wrong.

**Market data.** Good results are cached for an hour. A failed request is remembered for one minute,
so it doesn't slow every click but recovers soon after an outage.

**Privacy.** The Streamlit app parses files in memory and does not save them to disk. The REST API
may hold an upload over 1 MB in a temporary file while it reads it. Holding names and
weights are sent to Groq when you use the News impact tab; quantities, PAN and folio numbers are not.

## Known limits

- None of the file layouts has been checked against a real export. The Zerodha and Groww column names
  come from open-source projects that read those files. The CAS test uses a small generated PDF, and
  only the CAMS summary layout is tested; KFintech and detailed statements rely on casparser untested here.
- Excel files are not read. Groww and Zerodha Console give `.xlsx`, so save those as CSV first.
- NSDL and CDSL statements are not supported.
- Zerodha Console's pledged quantities are ignored; only "Quantity Available" is counted.
- A blank price counts as zero value, and a blank cost counts as zero cost, which shows the holding's
  full value as profit.
- Semicolon, tab and UTF-16 files, headings like `Avg. Cost (₹)` and numbers like `1,300/-` are rejected with
  an error. A fund CSV is treated as stocks, so it has no fund house view. `(5)` is read as 5, not -5.
- The automated tests use fake Groq and Anakin Wire replies. The real services were checked by hand on
  24 December 2026, with the sample portfolio.
