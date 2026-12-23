"""Builds small made-up PDFs for the tests. No real statement is stored in this repo."""
import io

from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen.canvas import Canvas

FUND_LINES = [
    "Name: Test Investor",
    "Fund: Example Large Cap Fund | Folio 1",
    "Units: 100.000 | NAV: 90.00 | Current Value: 9,000.00 | Invested: 7,000.00",
]


def text_pdf(lines, password=None):
    """A one-page PDF with one line of text per item."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer, encrypt=StandardEncryption(password, strength=128) if password else None)
    for i, line in enumerate(lines):
        canvas.drawString(40, 800 - 20 * i, line)
    canvas.save()
    return buffer.getvalue()


def cams_summary_pdf(password):
    """A CAMS-style summary statement, laid out the way casparser expects to read one."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(842, 595), encrypt=StandardEncryption(password, strength=128))
    canvas.setFont("Helvetica", 8)

    def left(x, y, text):
        canvas.drawString(x, y, text)

    def right(x, y, text):
        canvas.drawRightString(x, y, text)

    left(300, 570, "Consolidated Account Summary")
    left(300, 555, "As on 01-Jan-2026")
    for i, line in enumerate(["Email Id: test@example.com", "Test Investor", "1 Example Street", "Mobile: 0000000000"]):
        left(30, 530 - 12 * i, line)

    left(30, 440, "Folio No.")
    left(110, 440, "ISIN")
    left(190, 440, "Scheme Name")
    right(480, 440, "Cost Value")
    right(550, 440, "Unit Balance")
    left(575, 440, "NAV Date")
    right(680, 440, "NAV")
    right(750, 440, "Market Value")
    left(770, 440, "Registrar")

    left(30, 415, "Example Mutual Fund")
    left(30, 400, "1000001")
    left(110, 400, "INF000X01011")
    left(190, 400, "EX01-Example Large Cap Fund")
    right(480, 400, "7,000.00")
    right(550, 400, "100.000")
    left(575, 400, "01-Jan-2026")
    right(680, 400, "90.00")
    right(750, 400, "9,000.00")
    left(770, 400, "CAMS")
    left(30, 100, "CAMSCASWS-000000")
    canvas.save()
    return buffer.getvalue()
