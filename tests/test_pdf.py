import pytest
from fastapi.testclient import TestClient

from stock_portfolio_tracker.api import app
from stock_portfolio_tracker.parsers import ParseError, PasswordRequired, parse_file
from make_pdf import FUND_LINES, cams_summary_pdf, text_pdf

PAN = "ABCDE1234F"  # made up
client = TestClient(app)


def upload(data, password=""):
    return client.post("/api/portfolio", files={"file": ("cas.pdf", data)}, data={"password": password})


@pytest.mark.parametrize("typed", [PAN, PAN.lower()])
def test_backup_parser_uses_the_password(typed):
    resp = upload(text_pdf(FUND_LINES, PAN), typed)
    assert resp.status_code == 200
    assert resp.json()["summary"]["value"] == 9000


def test_password_with_lower_case_letters():
    p = parse_file("cas.pdf", text_pdf(FUND_LINES, "Secret1"), "Secret1")
    assert p.holdings[0].invested == 7000


def test_casparser_reads_an_encrypted_cams_summary():
    p = parse_file("cas.pdf", cams_summary_pdf(PAN), PAN)
    h = p.holdings[0]
    assert (h.name, h.amc) == ("Example Large Cap Fund", "Example Mutual Fund")
    assert (h.quantity, h.invested, h.current_value) == (100, 7000, 9000)


def test_missing_and_wrong_password_give_401_with_different_messages():
    data = text_pdf(FUND_LINES, PAN)
    missing, wrong = upload(data), upload(data, "nope")
    assert missing.status_code == wrong.status_code == 401
    assert "Enter" in missing.json()["detail"]
    assert "did not open" in wrong.json()["detail"]
    with pytest.raises(PasswordRequired):
        parse_file("cas.pdf", data)


@pytest.mark.parametrize("data", [b"", b"not a pdf", text_pdf(FUND_LINES)[:300]], ids=["empty", "garbage", "cut short"])
def test_unreadable_pdf_gives_400(data):
    resp = upload(data)
    assert resp.status_code == 400
    assert "could not be read" in resp.json()["detail"]


def test_pdf_without_funds_gives_400():
    assert upload(text_pdf(["Electricity bill"])).status_code == 400
    with pytest.raises(ParseError):
        parse_file("cas.pdf", text_pdf(["Electricity bill"]))
