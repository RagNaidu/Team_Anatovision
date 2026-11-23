"""Printable login slips + a QR code for the class link, from the one-time-password CSV (username,temporary_password).

  python scripts/make_class_slips.py [--csv ~/Desktop/anatovision_class_logins/seat_logins.csv] [--out ~/Desktop/anatovision_class_logins] [--url https://drstuart.gansonstreet.com] [--exclude lab60 ...]

Needs reportlab and qrcode[pil] (NOT part of the app: install them in a throw-away virtual environment). Writes slips.pdf (10 slips per Letter page, cut lines) and qr_drstuart.png
into --out with mode 600. The passwords are read from the CSV and printed on the slips only; nothing is printed to the terminal and the CSV is never copied into the repository.
"""
import argparse
import csv
import io
import os
from pathlib import Path

import qrcode
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

HOME = Path.home() / "Desktop" / "anatovision_class_logins"


def qr_image(url, box=10):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=box, border=3)
    q.add_data(url)
    q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").convert("RGB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(HOME / "seat_logins.csv"))
    ap.add_argument("--out", default=str(HOME))
    ap.add_argument("--url", default="https://drstuart.gansonstreet.com")
    ap.add_argument("--exclude", nargs="*", default=[], help="usernames that get no slip (for example a seat kept back for a test)")
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    rows = [r for r in csv.DictReader(open(Path(a.csv).expanduser(), newline="")) if r["username"] not in set(a.exclude)]
    img = qr_image(a.url, 12)
    png = out / "qr_drstuart.png"
    img.save(png)
    os.chmod(png, 0o600)
    buf = io.BytesIO()
    qr_image(a.url, 6).save(buf, "PNG")
    qr = ImageReader(io.BytesIO(buf.getvalue()))

    pdf_path = out / "slips.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=letter)
    W, H = letter
    cols, nrows, margin = 2, 5, 0.5 * inch
    sw, sh = (W - 2 * margin) / cols, (H - 2 * margin) / nrows
    for i, r in enumerate(rows):
        pos = i % (cols * nrows)
        if i and pos == 0:
            c.showPage()
        x = margin + (pos % cols) * sw
        y = H - margin - (pos // cols + 1) * sh
        c.setStrokeColorRGB(0.6, 0.6, 0.6)
        c.setDash(2, 3)
        c.rect(x, y, sw, sh)
        c.setDash()
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(x + 12, y + sh - 20, "AnatoVision lab assistant")
        c.setFont("Helvetica", 9)
        c.drawString(x + 12, y + sh - 33, "Open: " + a.url)
        c.setFont("Helvetica", 8.5)
        c.drawString(x + 12, y + sh - 54, "Username")
        c.setFont("Courier-Bold", 17)
        c.drawString(x + 12, y + sh - 71, r["username"])
        c.setFont("Helvetica", 8.5)
        c.drawString(x + 12, y + sh - 90, "One-time password")
        c.setFont("Courier-Bold", 22)
        c.drawString(x + 12, y + sh - 110, r["temporary_password"])
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(x + 12, y + 18, "You will set your own password when you first sign in.")
        c.drawString(x + 12, y + 8, "Keep this slip to yourself; hand it back at the end of class.")
        c.drawImage(qr, x + sw - 78, y + sh - 104, 66, 66)
    c.save()
    os.chmod(pdf_path, 0o600)
    print(f"wrote {len(rows)} slips on {(len(rows) + 9) // 10} pages and the QR code to {out} (passwords are not shown here)")


if __name__ == "__main__":
    main()
