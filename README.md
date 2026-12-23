# FolioSync

A portfolio tracker for Indian investors: upload a broker holdings CSV or a mutual fund CAS PDF
and see where your money is, how concentrated it is, and which of today's headlines touch it.

![Holdings tab with the made-up sample portfolio](docs/holdings.png)

*The app running on the made-up sample portfolio, without API keys.*

## What it does

- Reads holdings CSVs with different column names and with title rows above the table.
- Reads CAMS / KFintech CAS PDFs, including password-protected ones.
- Shows weight and P&L per holding, concentration, and mutual fund exposure per fund house.
- With API keys, asks an LLM which of today's headlines relate to your holdings, and shows a
  market tab (Nifty breadth, 52-week highs, IPOs).
- Offers the same functions as a REST API.

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env
streamlit run app.py
```

Then click "Use sample portfolio", or upload a file from `samples/`. The Holdings tab needs no API
key. The News impact tab needs `GROQ_API_KEY` and `ANAKIN_API_KEY` in `.env`, and the Market tab
needs `ANAKIN_API_KEY`; without them, those tabs show a message saying which key is missing.

Tests: `pytest -q` (no keys or network needed).
REST API: `uvicorn foliosync.api:app --port 8000`, then open http://localhost:8000/docs.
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
| `foliosync/parsers.py` | CSV or PDF to a `Portfolio` |
| `foliosync/analytics.py` | totals, weights, concentration, fund house totals, best and worst |
| `foliosync/insights.py` | matches headlines to holdings through Groq and checks the answer |
| `foliosync/market.py` | Anakin Wire client with polling, a timeout and a cache |
| `foliosync/api.py` | FastAPI routes |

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
number that wasn't in the list, are dropped. The text of the explanation itself is not checked.

**Market data.** Good results are cached for five minutes. A failed feed is remembered for one minute,
so it doesn't slow every click but recovers soon after an outage.

**Privacy.** Files are parsed in memory and the app does not save them to disk. Holding names and
weights are sent to Groq when you use the News impact tab; quantities, PAN and folio numbers are not.

## Known limits

- None of the file layouts has been checked against a real export. The Zerodha and Groww column names
  come from open-source projects that read those files. The CAS test uses a small generated PDF, and
  only the CAMS summary layout is tested; KFintech and detailed statements rely on casparser untested here.
- Excel files are not read. Groww and Zerodha Console give `.xlsx`, so save those as CSV first.
- NSDL and CDSL statements are not supported.
- Zerodha Console's pledged quantities are ignored; only "Quantity Available" is counted.
- A holding whose price cell is blank counts as zero value.
- The same fund held in two folios is counted once in the weights, so concentration is wrong for
  such a portfolio. The totals are still right.
- The Groq and Anakin Wire calls are tested with fake replies only; the current default model has not been
  called for real yet.
