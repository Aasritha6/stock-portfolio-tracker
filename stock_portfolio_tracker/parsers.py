"""Turn a broker CSV or a CAMS/KFintech CAS PDF into a list of holdings.

Every parser returns the same shape:

    Portfolio(holdings=[Holding(...)], investor={...}, source="csv" | "cas")

so the analytics and the UI never care where the data came from.
"""
from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import asdict, dataclass, field

import casparser
import pypdfium2 as pdfium


@dataclass
class Holding:
    name: str
    kind: str                 # "stock" or "mf"
    quantity: float           # shares or units
    invested: float
    current_value: float
    price: float = 0.0        # LTP or NAV
    amc: str = ""             # mutual funds only
    isin: str = ""

    @property
    def pnl(self) -> float:
        return self.current_value - self.invested

    @property
    def pnl_pct(self) -> float:
        return 100 * self.pnl / self.invested if self.invested else 0.0


@dataclass
class Portfolio:
    holdings: list[Holding]
    source: str
    investor: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "investor": self.investor,
            "holdings": [{**asdict(h), "pnl": round(h.pnl, 2), "pnl_pct": round(h.pnl_pct, 2)} for h in self.holdings],
        }


class ParseError(ValueError):
    pass


class PasswordRequired(ParseError):
    pass


# -- CSV (Zerodha / Groww / generic) -------------------------------------------
COLUMN_ALIASES = {
    "name": ["symbol", "instrument", "stock name", "instrument name", "scrip name", "name", "scheme name"],
    "quantity": ["qty.", "qty", "quantity", "quantity available", "units", "shares"],
    "avg_cost": ["avg. cost", "avg cost", "average cost", "avg. price", "avg price", "average price",
                 "average buy price", "avg. buy price", "avg buy price", "buy price"],
    "invested": ["invested", "invested value", "cost value", "buy value"],
    "value": ["cur. val", "current value", "market value", "present value", "closing value", "value"],
    "price": ["ltp", "current price", "market price", "close price", "closing price",
              "previous closing price", "price", "nav"],
}


def _to_float(x) -> float:
    text = str(x).lower().replace("rs.", "").replace(",", "")
    if not re.search(r"\d", text):
        return 0.0  # blank, "-", None
    try:
        return float(text)
    except ValueError:
        pass
    try:
        return float(re.sub(r"[^\d.\-]", "", text))  # drop the rupee sign and other text
    except ValueError:
        raise ParseError(f"Couldn't read {str(x)!r} as a number.") from None


def _find_column(columns: list[str], aliases: list[str]) -> str | None:
    lower = {c.strip().lower(): c for c in columns}
    for alias in aliases:
        if alias in lower:
            return lower[alias]
    return None


def _read_table(data: bytes) -> tuple[list[str], list[dict]]:
    """Return the header and the rows under it. Broker files often start with the client
    name, a date and totals, so the header is the first line that has both a name column
    and a quantity column."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin1")
    try:
        lines = [line for line in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in line)]
    except csv.Error as exc:
        raise ParseError(f"This file could not be read as a CSV: {exc}") from exc
    if not lines:
        raise ParseError("The CSV is empty.")
    for i, line in enumerate(lines):
        if _find_column(line, COLUMN_ALIASES["name"]) and _find_column(line, COLUMN_ALIASES["quantity"]):
            return line, [dict(zip(line, row)) for row in lines[i + 1:]]
    raise ParseError(f"Need at least a name/symbol and a quantity column. The first line is: {lines[0]}")


def parse_csv(data: bytes) -> Portfolio:
    header, rows = _read_table(data)
    cols = {key: _find_column(header, aliases) for key, aliases in COLUMN_ALIASES.items()}
    if not cols["avg_cost"] and not cols["invested"]:
        raise ParseError(f"No cost column found (such as 'Avg. cost' or 'Invested'). Found: {header}")
    if not cols["price"] and not cols["value"]:
        raise ParseError(f"No current price column found (such as 'LTP' or 'Current value'). Found: {header}")

    holdings = []
    for row in rows:
        name = row.get(cols["name"], "").strip()
        qty = _to_float(row.get(cols["quantity"]))
        if not name or qty <= 0 or name.lower().rstrip(":") in ("total", "grand total"):
            continue
        price = _to_float(row.get(cols["price"]))
        invested = _to_float(row.get(cols["invested"])) or _to_float(row.get(cols["avg_cost"])) * qty
        value = _to_float(row.get(cols["value"])) or price * qty
        holdings.append(Holding(name=name, kind="stock", quantity=qty, invested=invested,
                                current_value=value, price=price or (value / qty)))
    if not holdings:
        raise ParseError("No valid rows found in the CSV.")
    if not any(h.current_value for h in holdings):
        raise ParseError("Every holding has a current value of zero. Check the price column.")
    return Portfolio(holdings=holdings, source="csv")


# -- CAS PDF -----------------------------------------------------------------------
def parse_cas_pdf(data: bytes, password: str = "") -> Portfolio:
    """casparser handles the CAMS/KFintech layout. If it can't, fall back to reading
    the text and matching 'Fund: ... Units ... NAV ... Value ... Invested' lines."""
    password = _working_password(data, password.strip())
    try:
        return _parse_with_casparser(data, password)
    except Exception:  # noqa: BLE001 - not a CAS casparser understands
        portfolio = _parse_cas_text(_pdf_text(data, password))
        if portfolio is None:
            raise ParseError("Couldn't find any fund holdings in this PDF.") from None
        return portfolio


def _working_password(data: bytes, password: str) -> str:
    """Return the password that opens the PDF: as typed, or in capitals because PANs are."""
    for candidate in (password, password.upper()):
        try:
            pdfium.PdfDocument(data, password=candidate).close()
            return candidate
        except pdfium.PdfiumError as exc:
            if "password" not in str(exc).lower():
                raise ParseError("This file could not be read as a PDF. It may be damaged.") from exc
    if password:
        raise PasswordRequired("That password did not open the PDF.")
    raise PasswordRequired("This PDF is password-protected. Enter its password, which is often your PAN.")


def _parse_with_casparser(data: bytes, password: str) -> Portfolio:
    cas = casparser.read_cas_pdf(io.BytesIO(data), password=password, output="dict")
    if hasattr(cas, "model_dump"):
        cas = cas.model_dump()

    holdings = []
    for folio in cas.get("folios", []):
        for scheme in folio.get("schemes", []):
            val = scheme.get("valuation") or {}
            units = _to_float(scheme.get("close"))
            nav = _to_float(val.get("nav"))
            value = _to_float(val.get("value")) or units * nav
            if units <= 0:
                continue
            holdings.append(Holding(
                name=scheme.get("scheme", "Unknown scheme"), kind="mf", quantity=units,
                invested=_to_float(val.get("cost")), current_value=value, price=nav,
                amc=folio.get("amc", ""), isin=scheme.get("isin", "") or "",
            ))
    if not holdings:
        raise ParseError("casparser read the file but found no holdings.")
    info = cas.get("investor_info") or {}
    return Portfolio(holdings=holdings, source="cas", investor={"name": info.get("name", "")})


def _pdf_text(data: bytes, password: str) -> str:
    try:
        pdf = pdfium.PdfDocument(data, password=password)
        try:
            return "\n".join(page.get_textpage().get_text_bounded() for page in pdf)
        finally:
            pdf.close()
    except pdfium.PdfiumError as exc:
        raise ParseError("This PDF opened, but its pages could not be read. It may be damaged.") from exc


FUND_LINE = re.compile(
    r"Fund:\s*(?P<name>[^\n|]+?)\s*(?:\||\n)"
    r".*?Units[.:]?\s*(?P<units>[\d,.]+)"
    r".*?NAV[.:]?\s*[^\d]*(?P<nav>[\d,.]+)"
    r".*?Current Value[.:]?\s*[^\d]*(?P<value>[\d,.]+)"
    r".*?Invested[.:]?\s*[^\d]*(?P<invested>[\d,.]+)",
    re.IGNORECASE | re.DOTALL,
)


def _parse_cas_text(text: str) -> Portfolio | None:
    holdings = [
        Holding(name=m["name"].strip(), kind="mf", quantity=_to_float(m["units"]),
                invested=_to_float(m["invested"]), current_value=_to_float(m["value"]),
                price=_to_float(m["nav"]))
        for m in FUND_LINE.finditer(text)
    ]
    if not holdings:
        return None
    name = re.search(r"Name\s*:?\s*([A-Za-z .]+?)\s*(?:PAN|Email|\n)", text)
    return Portfolio(holdings=holdings, source="cas", investor={"name": name.group(1).strip() if name else ""})


def _check_numbers(portfolio: Portfolio) -> None:
    for h in portfolio.holdings:
        numbers = (h.quantity, h.price, h.invested, h.current_value)
        if not all(math.isfinite(n) and n >= 0 for n in numbers):
            raise ParseError(f"{h.name} has a negative or impossibly large number. Check that row.")


def parse_file(filename: str, data: bytes, password: str = "") -> Portfolio:
    name = filename.lower()
    if name.endswith((".xls", ".xlsx")):
        raise ParseError("Excel files are not supported. Open it and save it as CSV first.")
    portfolio = parse_cas_pdf(data, password) if name.endswith(".pdf") else parse_csv(data)
    _check_numbers(portfolio)
    return portfolio
