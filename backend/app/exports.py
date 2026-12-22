"""PDF and Excel export of invoices, purchase orders and report tables.

The builders are independent from the database: they take plain dictionaries so they can be
tested on their own.

Arabic in PDFs: reportlab does no text shaping, so Arabic strings are shaped with
arabic-reshaper and reordered with python-bidi, and drawn with the bundled Amiri font
(SIL Open Font License, see assets/fonts/OFL.txt).

Settings (environment variables, all optional):
  COMPANY_NAME      printed in the header of every document      (default "MOZAD ERP")
  COMPANY_PHONE     printed under the company name
  COMPANY_ADDRESS   printed under the company name
  CURRENCY_LABEL    appended to money amounts                    (default "ج.م")
  EXPORT_TIMEZONE   timezone for printed dates                   (default "Africa/Cairo")
"""

import io
import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

import arabic_reshaper
from bidi.algorithm import get_display
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONT_DIR = Path(__file__).parent / "assets" / "fonts"

COMPANY_NAME = os.getenv("COMPANY_NAME", "MOZAD ERP")
COMPANY_PHONE = os.getenv("COMPANY_PHONE", "")
COMPANY_ADDRESS = os.getenv("COMPANY_ADDRESS", "")
CURRENCY = os.getenv("CURRENCY_LABEL", "ج.م")

try:
    LOCAL_TZ = ZoneInfo(os.getenv("EXPORT_TIMEZONE", "Africa/Cairo"))
except Exception:  # unknown zone name or missing tzdata: fall back to UTC rather than failing exports
    LOCAL_TZ = timezone.utc

STATUS_LABEL = {"draft": "مسودة", "received": "تم الاستلام", "confirmed": "مؤكد", "cancelled": "ملغي", "partial": "استلام جزئي", "quotation": "عرض سعر", "pending": "بانتظار الاعتماد", "in_transit": "في الطريق", "rejected": "مرفوض"}
KIND_TITLE = {"sales": "فاتورة بيع", "quotation": "بيان أسعار", "purchase": "فاتورة مشتريات"}

PDF_MIME = "application/pdf"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ----------------------------------------------------------------------------- helpers
def fmt_money(value: Any) -> str:
    return f"{Decimal(str(value or 0)):,.2f}"


def fmt_int(value: Any) -> str:
    return f"{int(value or 0):,}"


def fmt_dt(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")


_ARABIC = re.compile("[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
_RESHAPER = arabic_reshaper.ArabicReshaper()


def visual(text: str) -> str:
    """Logical-order string -> string ready to draw left-to-right (shaped + bidi-reordered).

    Text without Arabic is returned unchanged: running it through the bidi algorithm with an
    RTL base would reorder things like "SO-12".
    """
    if not _ARABIC.search(text):
        return text
    return get_display(_RESHAPER.reshape(text), base_dir="R")  # type: ignore


_fonts_ready = False


def _register_fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    pdfmetrics.registerFont(TTFont("Amiri", str(FONT_DIR / "Amiri-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("Amiri-Bold", str(FONT_DIR / "Amiri-Bold.ttf")))
    _fonts_ready = True


# ----------------------------------------------------------------------------- PDF
PAGE_W, PAGE_H = A4
MARGIN = 40
RIGHT = PAGE_W - MARGIN
LEFT = MARGIN
CONTENT_W = PAGE_W - 2 * MARGIN
BOTTOM = 70  # keep the footer clear
INK = colors.HexColor("#1b2430")
MUTED = colors.HexColor("#6b778a")
RULE = colors.HexColor("#d5dbe3")
HEAD_BG = colors.HexColor("#eef2f7")
ACCENT = colors.HexColor("#1f6feb")


class _Pdf:
    def __init__(self, title: str):
        _register_fonts()
        self.buf = io.BytesIO()
        self.c = canvas.Canvas(self.buf, pagesize=A4)
        self.c.setTitle(title)
        self.c.setAuthor(COMPANY_NAME)
        self.page = 1
        self.y = PAGE_H - MARGIN

    # -- text primitives
    def width(self, text: str, font: str, size: float) -> float:
        return pdfmetrics.stringWidth(visual(text), font, size)

    def text(self, x: float, y: float, text: str, font="Amiri", size=11, align="r", color=INK) -> None:
        self.c.setFont(font, size)
        self.c.setFillColor(color)
        shown = visual(text)
        if align == "r":
            self.c.drawRightString(x, y, shown)
        elif align == "c":
            self.c.drawCentredString(x, y, shown)
        else:
            self.c.drawString(x, y, shown)

    def wrap(self, text: str, font: str, size: float, max_w: float) -> List[str]:
        """Greedy word wrap on logical text; each returned line is later shaped on its own."""
        lines: List[str] = []
        for para in (text or "").splitlines() or [""]:
            cur = ""
            for word in para.split():
                trial = f"{cur} {word}".strip()
                if cur and self.width(trial, font, size) > max_w:
                    lines.append(cur)
                    cur = word
                else:
                    cur = trial
                # a single word wider than the column: hard-split it
                while self.width(cur, font, size) > max_w and len(cur) > 1:
                    cut = len(cur)
                    while cut > 1 and self.width(cur[:cut], font, size) > max_w:
                        cut -= 1
                    lines.append(cur[:cut])
                    cur = cur[cut:]
            lines.append(cur)
        return lines

    def rule(self, y: float, color=RULE, width=0.7) -> None:
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width)
        self.c.line(LEFT, y, RIGHT, y)

    # -- page handling
    def footer(self) -> None:
        self.rule(BOTTOM - 14)
        self.text(RIGHT, BOTTOM - 30, f"صفحة {self.page}", size=9, color=MUTED)
        # The date is drawn separately: inside an Arabic string the bidi algorithm would reorder
        # its digit groups ("09:15 23-10-2026").
        stamp = datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")
        self.text(LEFT, BOTTOM - 30, stamp, size=9, color=MUTED, align="l")
        label = "طُبع في"
        label_right = LEFT + pdfmetrics.stringWidth(stamp, "Amiri", 9) + 6 + self.width(label, "Amiri", 9)
        self.text(label_right, BOTTOM - 30, label, size=9, color=MUTED)

    def new_page(self) -> None:
        self.footer()
        self.c.showPage()
        self.page += 1
        self.y = PAGE_H - MARGIN

    def ensure(self, needed: float, on_new_page=None) -> None:
        if self.y - needed < BOTTOM:
            self.new_page()
            if on_new_page:
                on_new_page()

    def finish(self) -> bytes:
        self.footer()
        self.c.save()
        return self.buf.getvalue()


def build_shift_pdf(shift: Dict[str, Any]) -> bytes:
    """Shift closing report (A4): cash reconciliation plus signature lines."""
    pdf = _Pdf(f"تقرير وردية {shift['id']}")
    c = pdf.c
    # ---- ترويسة موحّدة في الوسط (مطابقة باقي المستندات) — سطر الرقم بنفس المسافة المريحة (2026-11-20)
    _mixed_line(c, pdf, PAGE_W / 2, pdf.y - 24, "تقرير إغلاق وردية", size=20, font="Amiri-Bold")
    _mixed_line(c, pdf, PAGE_W / 2, pdf.y - 50, f"رقم الوردية: {shift['id']}", size=10.5, color=MUTED)
    pdf.y -= 60
    pdf.rule(pdf.y)
    pdf.y -= 24
    closed = shift["closed_at"] is not None
    rows = [
        ("الكاشير", shift["username"]),
        ("وقت الفتح", fmt_dt(shift["opened_at"])),
        ("وقت الإغلاق", fmt_dt(shift["closed_at"]) if closed else "الوردية ما زالت مفتوحة"),
    ]
    for label, value in rows:
        pdf.text(RIGHT, pdf.y, f"{label}:", font="Amiri-Bold", size=11.5, color=MUTED)  # type: ignore
        pdf.text(RIGHT - 100, pdf.y, value, size=11.5)  # type: ignore
        pdf.y -= 20
    pdf.y -= 8

    money_rows = [
        ("رصيد الافتتاح", shift["opening_cash"], False),
        ("+ نقدي مقبوض من العملاء", shift["cash_in"], False),
        ("+ مردود نقدي من الموردين (مرتجعات شراء)", shift["cash_refunds_in"], False),
        ("− نقدي مدفوع للموردين", shift["cash_out"], False),
        ("− مردود نقدي للعملاء (مرتجعات بيع)", shift["cash_refunds_out"], False),
        ("المتوقع في الدرج", shift["expected_cash"], True),
    ]
    if closed:
        money_rows += [("المعدود فعلياً", shift["counted_cash"], True)]
    for label, value, bold in money_rows:
        pdf.c.setFillColor(HEAD_BG if bold else colors.white)
        pdf.c.rect(LEFT, pdf.y - 7, CONTENT_W, 24, stroke=0, fill=1)
        pdf.text(RIGHT - 8, pdf.y, label, font="Amiri-Bold" if bold else "Amiri", size=12)
        pdf.text(LEFT + 8, pdf.y, f"{fmt_money(value)} {CURRENCY}", font="Amiri-Bold" if bold else "Amiri", size=12, align="l")
        pdf.y -= 26
    if closed:
        d = Decimal(str(shift["difference"] or 0))
        word = "مطابق" if d == 0 else ("زيادة" if d > 0 else "عجز")
        color = colors.HexColor("#1a7f37") if d == 0 else colors.HexColor("#b42318")
        pdf.text(RIGHT - 8, pdf.y - 4, "الفرق", font="Amiri-Bold", size=14, color=color)
        pdf.text(LEFT + 8, pdf.y - 4, word if d == 0 else f"{word} {fmt_money(abs(d))} {CURRENCY}", font="Amiri-Bold", size=14, align="l", color=color)
        pdf.y -= 34
    pdf.text(RIGHT - 8, pdf.y, f"مقبوضات غير نقدية (لا تدخل الدرج): {fmt_money(shift['other_methods_in'])} {CURRENCY}", size=10.5, color=MUTED)  # type: ignore
    pdf.y -= 22
    if shift.get("notes"):
        pdf.text(RIGHT - 8, pdf.y, "ملاحظات:", font="Amiri-Bold", size=11, color=MUTED)
        pdf.y -= 16
        for ln in pdf.wrap(shift["notes"], "Amiri", 11, CONTENT_W - 16):
            pdf.text(RIGHT - 8, pdf.y, ln, size=11)
            pdf.y -= 15
    pdf.y -= 50
    for x, label in ((RIGHT, "توقيع الكاشير"), (LEFT + 190, "توقيع المراجع")):
        pdf.c.setStrokeColor(RULE)
        pdf.c.line(x - 170, pdf.y, x, pdf.y)
        pdf.text(x, pdf.y - 16, label, size=10.5, color=MUTED)  # type: ignore
    return pdf.finish()


RECEIPT_W = 226.8  # 80 mm thermal paper


def build_receipt_pdf(doc: Dict[str, Any]) -> bytes:
    """Narrow receipt for 80 mm thermal printers. Page height grows with the content (one continuous strip)."""
    _register_fonts()
    inner = RECEIPT_W - 20

    def w(text, font, size):
        return pdfmetrics.stringWidth(visual(text), font, size)

    def wrap(text, font, size):
        lines, cur = [], ""
        for word in (text or "").split():
            trial = f"{cur} {word}".strip()
            if cur and w(trial, font, size) > inner:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        return lines + [cur]

    # Lay everything out first as (kind, payload) rows so the page height is known before drawing.
    rows: List[Tuple[str, Any]] = [("title", COMPANY_NAME)]
    for extra in (COMPANY_ADDRESS, COMPANY_PHONE):
        if extra:
            rows.append(("small", extra))
    rows += [("rule", None), ("kv", ("فاتورة", doc["number"])), ("kv", ("التاريخ", fmt_dt(doc["date"]))), ("kv", ("العميل", doc["party"]["name"]))]
    if doc.get("cashier"):
        rows.append(("kv", ("الكاشير", doc["cashier"])))
    rows.append(("rule", None))
    for it in doc["items"]:
        for ln in wrap(it["name"], "Amiri-Bold", 10):
            rows.append(("name", ln))
        rows.append(("line", (f"{it['quantity']} × {fmt_money(it['price'])}", fmt_money(it["total"]))))
    rows += [("rule", None), ("total", ("الإجمالي", f"{fmt_money(doc['total'])} {CURRENCY}"))]
    if doc.get("paid") is not None:
        rows.append(("kv", ("المدفوع", f"{fmt_money(doc['paid'])} {CURRENCY}")))
        if Decimal(str(doc["remaining"] or 0)) > 0:
            rows.append(("kv", ("المتبقي", f"{fmt_money(doc['remaining'])} {CURRENCY}")))
    rows += [("rule", None), ("small", "شكراً لتعاملكم معنا")]

    heights = {"title": 24, "small": 14, "rule": 10, "kv": 15, "name": 14, "line": 15, "total": 22}
    page_h = 20 + sum(heights[k] for k, _ in rows)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(RECEIPT_W, page_h))
    c.setTitle(f"إيصال {doc['number']}")
    y = page_h - 10
    xr, xl = RECEIPT_W - 10, 10
    for kind, val in rows:
        y -= heights[kind]
        c.setFillColor(INK)
        if kind == "title":
            c.setFont("Amiri-Bold", 15); c.drawCentredString(RECEIPT_W / 2, y + 6, visual(val))
        elif kind == "small":
            c.setFont("Amiri", 9); c.setFillColor(MUTED); c.drawCentredString(RECEIPT_W / 2, y + 4, visual(val))
        elif kind == "rule":
            c.setStrokeColor(MUTED); c.setDash(2, 2); c.line(xl, y + 5, xr, y + 5); c.setDash()
        elif kind == "kv":
            c.setFont("Amiri", 10); c.drawRightString(xr, y + 3, visual(val[0] + ":")); c.drawString(xl, y + 3, visual(val[1]))
        elif kind == "name":
            c.setFont("Amiri-Bold", 10); c.drawRightString(xr, y + 3, visual(val))
        elif kind == "line":
            c.setFont("Amiri", 10); c.drawRightString(xr, y + 3, visual(val[0])); c.drawString(xl, y + 3, visual(val[1]))
        elif kind == "total":
            c.setFont("Amiri-Bold", 13); c.drawRightString(xr, y + 4, visual(val[0])); c.drawString(xl, y + 4, visual(val[1]))
    c.showPage()
    c.save()
    return buf.getvalue()


# ---------- الشكل الموحّد المطابق للشاشة (pages/Orders.tsx و pages/Returns.tsx في العرض)
STATUS_PILL = {
    "draft": ("#fff4d6", "#9a5b00"), "partial": ("#fff4d6", "#9a5b00"),
    "received": ("#e6f6ee", "#1a7f4b"), "confirmed": ("#e8f0fe", "#1f6feb"),
    "quotation": ("#e8f0fe", "#1f6feb"), "cancelled": ("#eceff3", "#6b778a"),
    "pending": ("#fff4d6", "#9a5b00"), "in_transit": ("#e8f0fe", "#1f6feb"), "rejected": ("#fdecea", "#c93c37"),
}
PAYMENT_PILL = {"paid": ("#e6f6ee", "#1a7f4b"), "partial": ("#fff4d6", "#9a5b00"), "unpaid": ("#fdecea", "#c93c37")}
PAYMENT_LABEL = {"paid": "مدفوع", "partial": "جزئي", "unpaid": "غير مدفوع"}


def _pill(c: canvas.Canvas, pdf: "_Pdf", x: float, y: float, text: str, bg: str, fg: str, align: str = "r") -> float:
    """شارة ملونة بحواف دائرية كشارات الشاشة — تعيد عرضها."""
    w = pdf.width(text, "Amiri-Bold", 10) + 18
    x0 = x - w if align == "r" else x
    c.setFillColor(colors.HexColor(bg))
    c.roundRect(x0, y - 6, w, 20, 10, stroke=0, fill=1)
    pdf.text(x0 + w / 2, y, text, font="Amiri-Bold", size=10, align="c", color=colors.HexColor(fg))
    return w


def _field_box(c: canvas.Canvas, pdf: "_Pdf", x_right: float, y: float, label: str, value: Any, box_w: float) -> float:
    """حقل الشاشة: الملصق فوق الصندوق بمسافة واضحة، والقيمة ممركزة عموديًا داخل الصندوق — يعيد y أسفل الحقل."""
    pdf.text(x_right, y, label, size=9.5, color=MUTED)
    lines = pdf.wrap(str(value if value not in (None, "") else "—"), "Amiri", 10, box_w - 16)
    box_h = max(24, len(lines) * 13 + 14)
    box_top = y - 10  # مسافة واضحة بين الملصق وحافة الصندوق العلوية
    c.setStrokeColor(RULE)
    c.setFillColor(colors.white)
    c.roundRect(x_right - box_w, box_top - box_h, box_w, box_h, 6, stroke=1, fill=1)
    ly = box_top - 17  # أول سطر قيمة داخل الصندوق (ممركز مع هامش آمن لنزول الحروف)
    for ln in lines:
        pdf.text(x_right - 9, ly, ln, size=10)
        ly -= 13
    return box_top - box_h - 10


def _mixed_line(c: canvas.Canvas, pdf: "_Pdf", cx: float, y: float, rtl_text: str, ltr_text: str = "", size: float = 10.5, font: str = "Amiri", color: Any = INK) -> None:
    """سطر عربي يليه نص لاتيني/أرقام إلى يساره — يُرسمان منفصلين كي لا يقلب bidi مجموعات الأرقام
    (نمط التذييل: التاريخ يُرسم منفصلًا عن النص العربي). يُوسَّط السطر المدموج حول cx."""
    rtl_w = pdf.width(rtl_text, font, size) if rtl_text else 0
    ltr_w = pdf.width(ltr_text, font, size) if ltr_text else 0
    gap = 6 if rtl_w and ltr_w else 0
    x_start = cx + (rtl_w + gap + ltr_w) / 2  # الحافة اليمنى للسطر المدموج
    if rtl_text:
        pdf.text(x_start, y, rtl_text, font=font, size=size, color=color)
    if ltr_text:
        # النص اللاتيني ينتهي عند حافته اليسرى (بلا bidi) — يمتد يسارًا لا يمينًا فوق العربي
        pdf.text(x_start - rtl_w - gap, y, ltr_text, font=font, size=size, align="r", color=color)


def _render_invoice_pdf(doc: Dict[str, Any]) -> bytes:
    """الشكل الموحّد المطابق للشاشة:
    ترويسة في الوسط (العنوان · الرقم · التاريخ) · حقول بعمودين · جدول بنود بشريط رأس ·
    بطاقة ملخص بأرقام كبيرة · سطر السداد · ملاحظات في صندوق.
    المفاتيح: screen_title (عربي) · title_number (اختياري: الرقم اللاتيني بجواره) ·
    number_line_rtl / number_line_ltr (سطر الرقم) · date ·
    meta_right/meta_left = [(label, value, pill(بج، نص) أو None)] · columns = [(name, w, align)] ·
    rows = [{name, cells: [...]}] (العمود الأول اسم ملفوف) · summary_blocks = [(label, value, accent)] ·
    payment_line · notes · eta_uuid/eta_long_id (فاتورة البيع) · currency_code/foreign_total/exchange_rate."""
    pdf = _Pdf(f"{doc['screen_title']} {doc.get('number') or ''}".strip())
    c = pdf.c

    # ---- نموذج المستند (إن وُجد): الشكل الجاهز + إعدادات الهوية — بلا نموذج = الكلاسيكي المدمج
    tpl = doc.get("template") if isinstance(doc.get("template"), dict) else {}
    layout = tpl.get("layout", "classic")
    tpl_accent = tpl.get("accent")
    tpl_accent_c = colors.HexColor(tpl_accent) if _is_valid_hex(tpl_accent) else ACCENT
    accent_tint = _tint(tpl_accent_c, 0.85)  # خلفية فاتحة من لون الهوية
    title_size = {"classic": 20, "modern": 22, "compact": 15}[layout if layout in ("classic", "modern", "compact") else "classic"]
    row_size, row_lead, row_min_h = {"classic": (10.5, 14, 26), "modern": (10.5, 14, 26), "compact": (9.5, 12, 20)}[layout if layout in ("classic", "modern", "compact") else "classic"]
    head_note = tpl.get("header_note")
    foot_note = tpl.get("footer_note")

    # ---- ترويسة في الوسط (مطابقة quotation-editor-head على الشاشة)
    # النص العربي والأرقام يُرسمان منفصلين كي لا يقلب bidi مجموعات الأرقام (نمط التذييل)
    if layout == "modern":
        # شريط هوية علوي بلون النموذج
        c.setFillColor(accent_tint)
        c.rect(0, PAGE_H - 8, PAGE_W, 8, stroke=0, fill=1)
        c.rect(LEFT, pdf.y - 34, CONTENT_W, 34, stroke=0, fill=1)
    _mixed_line(c, pdf, PAGE_W / 2, pdf.y - 24, doc["screen_title"], doc.get("title_number") or "", size=title_size, font="Amiri-Bold", color=(tpl_accent_c if layout == "modern" else INK))
    # سطر الرقم يبعد 8 نقاط إضافية عن العنوان (ملاحظة 2026-11-20: المسافة كانت ضيقة في المعاينة والمطبوع)
    _mixed_line(c, pdf, PAGE_W / 2, pdf.y - 50, doc.get("number_line_rtl") or "", doc.get("number_line_ltr") or "", size=10.5 if layout != "compact" else 9.5, color=MUTED)
    _mixed_line(c, pdf, PAGE_W / 2, pdf.y - 66, "التاريخ:", fmt_dt(doc["date"]), size=10.5 if layout != "compact" else 9.5, color=MUTED)
    if head_note:
        _mixed_line(c, pdf, PAGE_W / 2, pdf.y - 82, head_note, "", size=9.5, color=MUTED)
        pdf.y -= 88
    else:
        pdf.y -= 80

    # ---- حقول منظومة الضرائب (عند الإرسال): UUID + Long ID + QR للتحقق — متطلب على فاتورة البيع المرسلة
    if doc.get("eta_uuid"):
        from reportlab.graphics.barcode.qr import QrCodeWidget
        from reportlab.graphics.shapes import Drawing as _Drawing
        from reportlab.graphics.renderPDF import draw as _draw
        qr = QrCodeWidget(str(doc.get("eta_long_id") or doc["eta_uuid"]))
        qr_drawing = _Drawing(52, 52)
        qr_drawing.add(qr)
        qr_y = pdf.y - 6
        _draw(qr_drawing, c, LEFT, qr_y - 52)
        pdf.text(LEFT + 60, qr_y - 8, "منظومة الفاتورة الإلكترونية", font="Amiri-Bold", size=9.5, align="l", color=MUTED)
        pdf.text(LEFT + 60, qr_y - 22, f"UUID: {doc['eta_uuid']}", size=8.5, align="l", color=MUTED)
        pdf.text(LEFT + 60, qr_y - 36, f"Long ID: {doc.get('eta_long_id') or '—'}", size=8.5, align="l", color=MUTED)
        pdf.y -= 62

    pdf.rule(pdf.y)
    pdf.y -= 16

    # ---- الحقول بعمودين كالشاشة (الأيمن أولًا في RTL)
    col_w = (CONTENT_W - 24) / 2
    x_left_col = RIGHT - col_w - 24
    y_r, y_l = pdf.y, pdf.y
    for entry in doc.get("meta_right") or []:
        label, value, pill = entry[0], entry[1], entry[2] if len(entry) > 2 else None
        if pill:
            pdf.text(RIGHT, y_r, label, size=9.5, color=MUTED)  # type: ignore
            _pill(c, pdf, RIGHT, y_r - 20, str(value), pill[0], pill[1], align="r")
            y_r -= 44
        else:
            y_r = _field_box(c, pdf, RIGHT, y_r, label, value, col_w)
    for entry in doc.get("meta_left") or []:
        label, value, pill = entry[0], entry[1], entry[2] if len(entry) > 2 else None
        if pill:
            pdf.text(x_left_col, y_l, label, size=9.5, color=MUTED)  # type: ignore
            _pill(c, pdf, x_left_col, y_l - 20, str(value), pill[0], pill[1], align="r")
            y_l -= 44
        else:
            y_l = _field_box(c, pdf, x_left_col, y_l, label, value, col_w)
    pdf.y = min(y_r, y_l) - 6
    pdf.rule(pdf.y)
    pdf.y -= 14

    # ---- جدول البنود (الأعمدة بترتيب RTL منطقي: الأول في أقصى اليمين) — العمود الأول اسم ملفوف
    cols: List[Tuple[str, float, str]] = doc["columns"]
    assert abs(sum(w for _, w, _ in cols) - CONTENT_W) < 1, "column widths must fill the page"
    pad = 5

    def col_spans() -> List[Tuple[float, float]]:
        spans, x = [], RIGHT
        for _, w, _ in cols:
            spans.append((x - w, x))
            x -= w
        return spans

    def table_header() -> None:
        h = 24 if layout != "compact" else 20
        c.setFillColor(accent_tint if layout in ("modern", "compact") else HEAD_BG)
        c.rect(LEFT, pdf.y - h, CONTENT_W, h, stroke=0, fill=1)
        for (name, _, _), (x0, x1) in zip(cols, col_spans()):
            pdf.text((x0 + x1) / 2, pdf.y - 16 if layout != "compact" else pdf.y - 14, name, font="Amiri-Bold", size=10.5 if layout != "compact" else 9.5, align="c", color=MUTED)  # type: ignore
        pdf.y -= h

    table_header()
    font, size, lead = "Amiri", row_size, row_lead
    name_ci = int(doc.get("name_col", 0))  # عمود اسم الصنف الملفوف (الافتراضي أول عمود)
    for row in doc["rows"]:
        cells = row["cells"]
        name_w = cols[name_ci][1] - 2 * pad
        name_lines = pdf.wrap(row["name"], font, size, name_w)
        row_h = max(row_min_h, len(name_lines) * lead + 10)
        pdf.ensure(row_h + 4, on_new_page=table_header)
        base = pdf.y - 17
        for ci, ((_, _, align), (x0, x1)) in enumerate(zip(cols, col_spans())):
            if ci == name_ci:
                for li, ln in enumerate(name_lines):
                    pdf.text(x1 - pad, base - li * lead, ln, size=size)  # type: ignore
            elif align == "c":
                pdf.text((x0 + x1) / 2, base, cells[ci - 1 if ci > name_ci else ci], size=size, align="c")  # type: ignore
        pdf.y -= row_h
        pdf.rule(pdf.y)

    # ---- بطاقة الملخص بأرقام كبيرة كالشاشة (pos-summary-total)
    blocks = doc.get("summary_blocks") or []
    if blocks:
        pdf.ensure(96)
        pdf.y -= 6
        card_h = 62
        c.setStrokeColor(RULE)
        c.setFillColor(colors.white)
        c.roundRect(LEFT, pdf.y - card_h, CONTENT_W, card_h, 8, stroke=1, fill=1)
        n = len(blocks)
        gap = 18
        bw = (CONTENT_W - gap * (n - 1)) / n
        top = pdf.y - 4
        for i, (label, value, accent) in enumerate(blocks):
            cx = RIGHT - bw / 2 - i * (bw + gap)
            pdf.text(cx, top - 16, label, size=9.5, color=MUTED, align="c")
            pdf.text(cx, top - 38, f"{fmt_money(value)} {CURRENCY}", font="Amiri-Bold", size=15, align="c", color=(tpl_accent_c if (accent or layout == "modern") else INK))  # type: ignore
        pdf.y -= card_h + 12

    if doc.get("payment_line"):
        pdf.text(PAGE_W / 2, pdf.y, doc["payment_line"], size=10, align="c", color=MUTED)
        pdf.y -= 20

    # العملة الأجنبية (إن وجدت): المبلغ الأجنبي وسعر الصرف لحظة الإصدار
    if doc.get("currency_code") and doc.get("foreign_total"):
        pdf.text(PAGE_W / 2, pdf.y, f"{doc['currency_code']}: {fmt_money(doc['foreign_total'])} @ {fmt_money(doc['exchange_rate'])}", size=10, align="c", color=MUTED)
        pdf.y -= 18

    # ---- ملاحظات في صندوق كحقل الشاشة
    # تنسيق المسافات (ملاحظة 2026-11-20): فجوة مريحة بين السطر السابق والتسمية،
    # وبين التسمية والصندوق، وبعد الصندوق — كانت محشورة (6 نقاط من كل جهة)
    if doc.get("notes"):
        pdf.ensure(90)
        pdf.y -= 14
        pdf.text(RIGHT, pdf.y, "ملاحظات:", size=9.5, color=MUTED)
        pdf.y -= 12
        note_lines = pdf.wrap(doc["notes"], "Amiri", 10.5, CONTENT_W - 20)
        h = max(32, len(note_lines) * 14 + 12)
        c.setStrokeColor(RULE)
        c.setFillColor(colors.white)
        c.roundRect(LEFT, pdf.y - h, CONTENT_W, h, 6, stroke=1, fill=1)
        ly = pdf.y - 16
        for ln in note_lines:
            pdf.text(RIGHT - 10, ly, ln, size=10.5)  # type: ignore
            ly -= 14
        pdf.y -= h + 14

    # ---- خطوط توقيع: المستند يمررها (التحويل) أو النموذج يفرضها/يخفيها
    sigs = list(doc.get("signature_lines") or [])
    show_sig = tpl.get("show_signature")
    if show_sig is True and not sigs:
        sigs = ["المستلم", "المسلّم"]
    if show_sig is False:
        sigs = []
    if sigs:
        pdf.ensure(64)
        pdf.y -= 42
        n = max(1, len(sigs))
        slot = CONTENT_W / n
        for i, label in enumerate(sigs):
            x_end = RIGHT - i * slot
            c.setStrokeColor(RULE)
            c.line(x_end - slot + 40, pdf.y, x_end, pdf.y)
            pdf.text(x_end, pdf.y - 16, label, size=10.5 if layout != "compact" else 9.5, color=MUTED)  # type: ignore

    if foot_note:
        pdf.ensure(20)
        pdf.text(PAGE_W / 2, pdf.y - 4, foot_note, size=9.5, align="c", color=MUTED)

    return pdf.finish()


def _is_valid_hex(value: Any) -> bool:
    v = str(value or "").strip()
    return len(v) == 7 and v.startswith("#") and all(ch in "0123456789abcdefABCDEF" for ch in v[1:])


def _tint(color, factor: float):
    """مزج لون نحو الأبيض (خلفيات فاتحة من لون الهوية)."""
    return colors.Color(
        red=color.red + (1 - color.red) * factor,
        green=color.green + (1 - color.green) * factor,
        blue=color.blue + (1 - color.blue) * factor,
    )


def build_document_pdf(doc: Dict[str, Any]) -> bytes:
    """فاتورة البيع/المشتريات PDF — الشكل الموحّد المطابق للشاشة.
    المفاتيح تُجهَّز في `_document` (routers/orders/documents.py) — التفاصيل في `_render_invoice_pdf`."""
    return _render_invoice_pdf(doc)


def build_purchase_return_pdf(doc: Dict[str, Any]) -> bytes:
    """فاتورة مرتجع مشتريات PDF — الشكل الموحّد المطابق للشاشة.
    المفاتيح تُجهَّز في routers/returns.py — التفاصيل في `_render_invoice_pdf`."""
    return _render_invoice_pdf(doc)


# ----------------------------------------------------------------------------- Excel
_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
THIN = Side(style="thin", color="D5DBE3")
BORDER = Border(bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="EEF2F7")
MONEY_FMT = "#,##0.00"


def _text(ws, row: int, col: int, value: Any, bold=False, color: Optional[str] = None, size: Optional[int] = None):
    """Writes user-controlled text as a *string* cell.

    openpyxl turns any string starting with "=" into a formula; a product named "=HYPERLINK(...)"
    would then execute when the file is opened. Forcing the cell type to string prevents that.
    """
    cell = ws.cell(row=row, column=col)
    cell.value = _ILLEGAL.sub("", str(value))
    cell.data_type = "s"
    cell.font = Font(name="Arial", bold=bold, color=color, size=size or 11)
    cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True, readingOrder=2)
    return cell


def _number(ws, row: int, col: int, value: Any, money: bool = False, bold=False):
    cell = ws.cell(row=row, column=col, value=float(Decimal(str(value or 0))))
    cell.number_format = MONEY_FMT if money else "#,##0"
    cell.font = Font(name="Arial", bold=bold)
    cell.alignment = Alignment(horizontal="center", vertical="center")
    return cell


def _safe_sheet_name(name: str) -> str:
    return re.sub(r"[\[\]:*?/\\]", " ", name).strip()[:31] or "Sheet"


def build_document_xlsx(doc: Dict[str, Any]) -> bytes:
    """doc = {kind, number, date, status, party_label, party{name,phone,email,address}, warehouse,
    price_label, items[{name,sku,unit,quantity,price,total}], total, notes}"""
    wb = Workbook()
    ws = wb.active
    ws.title = _safe_sheet_name(f"{KIND_TITLE[doc['kind']]} {doc['number']}")  # type: ignore
    ws.sheet_view.rightToLeft = True  # type: ignore

    r = 1
    _text(ws, r, 1, COMPANY_NAME, bold=True, size=16)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)  # type: ignore
    r += 1
    _text(ws, r, 1, f"{KIND_TITLE[doc['kind']]}  #{doc['number']}", bold=True, size=13, color="1F6FEB")
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)  # type: ignore
    r += 2

    party = doc["party"]
    info = [
        (doc["party_label"], party["name"]),
        ("الهاتف", party.get("phone")),
        ("البريد", party.get("email")),
        ("العنوان", party.get("address")),
        ("التاريخ", fmt_dt(doc["date"])),
        ("المخزن", doc.get("warehouse")),
        ("الحالة", STATUS_LABEL.get(doc["status"], doc["status"])),
    ]
    for label, value in info:
        if value:
            _text(ws, r, 1, label, bold=True, color="6B778A")
            _text(ws, r, 2, value)
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)  # type: ignore
            r += 1
    r += 1

    headers = ["#", "المنتج", "الكود", "الكمية", doc["price_label"], "الإجمالي"]
    for i, h in enumerate(headers, 1):
        cell = _text(ws, r, i, h, bold=True, color="6B778A")
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", readingOrder=2)
    head_row = r
    r += 1
    for idx, it in enumerate(doc["items"], 1):
        _number(ws, r, 1, idx)
        _text(ws, r, 2, it["name"])
        c3 = _text(ws, r, 3, it.get("sku") or "")
        c3.alignment = Alignment(horizontal="center", readingOrder=2)
        _number(ws, r, 4, it["quantity"])
        _number(ws, r, 5, it["price"], money=True)
        _number(ws, r, 6, it["total"], money=True)
        for col in range(1, 7):
            ws.cell(row=r, column=col).border = BORDER  # type: ignore
        r += 1

    r += 1
    _text(ws, r, 5, f"الإجمالي ({CURRENCY})", bold=True)
    total_cell = _number(ws, r, 6, doc["total"], money=True, bold=True)
    total_cell.fill = HEAD_FILL
    r += 2
    if doc.get("notes"):
        _text(ws, r, 1, "ملاحظات", bold=True, color="6B778A")
        _text(ws, r, 2, doc["notes"])
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)  # type: ignore
        ws.row_dimensions[r].height = 15 * max(1, len(doc["notes"]) // 60 + 1)  # type: ignore

    for col, width in zip("ABCDEF", (6, 38, 16, 12, 16, 18)):
        ws.column_dimensions[col].width = width  # type: ignore
    ws.freeze_panes = ws.cell(row=head_row + 1, column=1)  # type: ignore
    ws.page_setup.orientation = "portrait"  # type: ignore
    ws.page_setup.fitToWidth = 1  # type: ignore
    ws.sheet_properties.pageSetUpPr.fitToPage = True  # type: ignore
    ws.page_setup.fitToHeight = 0  # type: ignore

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# A report workbook: any number of titled tables. Cell kinds: ("text"|"int"|"money", value).
Table = Tuple[str, Sequence[str], Sequence[Sequence[Tuple[str, Any]]]]


def build_tables_xlsx(title: str, subtitle: str, tables: Iterable[Table]) -> bytes:
    """One sheet per table, each with a title row, a header row and typed data rows."""
    wb = Workbook()
    wb.remove(wb.active)  # type: ignore
    used: set = set()
    for name, headers, rows in tables:
        sheet_name = _safe_sheet_name(name)
        base, n = sheet_name, 2
        while sheet_name in used:  # sheet names must be unique
            sheet_name = f"{base[:28]} {n}"
            n += 1
        used.add(sheet_name)
        ws = wb.create_sheet(sheet_name)
        ws.sheet_view.rightToLeft = True
        _text(ws, 1, 1, f"{COMPANY_NAME} — {title}", bold=True, size=14)
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(2, len(headers)))
        _text(ws, 2, 1, subtitle, color="6B778A")
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(2, len(headers)))
        for i, h in enumerate(headers, 1):
            cell = _text(ws, 4, i, h, bold=True, color="6B778A")
            cell.fill = HEAD_FILL
            cell.alignment = Alignment(horizontal="center", vertical="center", readingOrder=2)
        for ri, row in enumerate(rows, 5):
            for ci, (kind, value) in enumerate(row, 1):
                if kind == "money":
                    _number(ws, ri, ci, value, money=True)
                elif kind == "quantity":
                    _number(ws, ri, ci, value).number_format = "#,##0.###"
                elif kind == "int":
                    _number(ws, ri, ci, value)
                else:
                    _text(ws, ri, ci, value if value is not None else "")
                ws.cell(row=ri, column=ci).border = BORDER
        for ci, h in enumerate(headers, 1):
            longest = max([len(str(h))] + [len(str(r[ci - 1][1])) for r in rows if ci - 1 < len(r)])
            ws.column_dimensions[get_column_letter(ci)].width = min(48, max(12, longest + 3))
        ws.freeze_panes = "A5"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def build_tables_pdf(title: str, subtitle: str, tables: Iterable[Table]) -> bytes:
    """تقرير PDF عام: جداول RTL بنفس عقد build_tables_xlsx (text/int/money)."""
    pdf = _Pdf(title)
    c = pdf.c
    pdf.text(RIGHT, pdf.y - 16, COMPANY_NAME, font="Amiri-Bold", size=18)
    pdf.text(LEFT, pdf.y - 16, title, font="Amiri-Bold", size=18, align="l", color=ACCENT)
    pdf.y -= 34
    pdf.text(RIGHT, pdf.y, subtitle, size=11, color=MUTED)
    pdf.y -= 20
    for name, headers, rows in tables:
        pdf.ensure(60)
        pdf.text(RIGHT, pdf.y, name, font="Amiri-Bold", size=13)
        pdf.y -= 10
        # الأعمدة: أول عمود في أقصى اليمين، والعرض يُقسم بالتساوي ما عدا الأول (نص)
        n = len(headers)
        first_w = min(0.4 * CONTENT_W, max(110.0, CONTENT_W / max(2, n)))
        other_w = (CONTENT_W - first_w) / max(1, n - 1)
        widths = [first_w] + [other_w] * (n - 1)

        def header() -> None:
            c.setFillColor(HEAD_BG)
            c.rect(LEFT, pdf.y - 6, CONTENT_W, 20, stroke=0, fill=1)
            x = RIGHT
            for h, w in zip(headers, widths):
                pdf.text(x - 4, pdf.y, h, font="Amiri-Bold", size=10, color=MUTED)  # type: ignore
                x -= w
            pdf.y -= 22

        header()
        for row in rows:
            pdf.ensure(22, header)
            x = RIGHT
            for (kind, value), w in zip(row, widths):
                if kind == "money":
                    shown = fmt_money(value)
                elif kind == "int":
                    shown = fmt_int(value)
                else:
                    shown = str(value if value is not None else "—")
                pdf.text(x - 4, pdf.y, shown, size=10)
                x -= w
            pdf.rule(pdf.y - 7)
            pdf.y -= 20
        pdf.y -= 12
    return pdf.finish()


def decorate_template_xlsx(content: bytes, required_titles: Sequence[str], yes_no_title: Optional[str] = "نشط") -> bytes:
    """Add a data-validation dropdown on the yes/no column and highlight required headers."""
    import openpyxl
    from openpyxl.comments import Comment
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.load_workbook(io.BytesIO(content))
    ws = wb.active
    req_fill = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
    req_font = Font(color="7F6000", bold=True)
    yes_col = None
    for c in range(1, (ws.max_column or 0) + 1):  # type: ignore
        title = str(ws.cell(row=4, column=c).value or "").strip()
        if not title:
            continue
        if title.split("(")[0].strip() in required_titles:
            cell = ws.cell(row=4, column=c)
            cell.fill = req_fill
            cell.font = req_font
            cell.comment = Comment("عمود مطلوب — لا تتركه فاضيًا", "MOZAD ERP", height=100, width=220)
        if title == yes_no_title:
            yes_col = c
    if yes_col:
        dv = DataValidation(type="list", formula1='"نعم,لا"', allow_blank=True)
        dv.error = "القيمة المسموحة: نعم أو لا فقط"
        dv.errorTitle = "قيمة غير صالحة"
        ws.add_data_validation(dv)
        dv.add(f"{get_column_letter(yes_col)}5:{get_column_letter(yes_col)}500")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ----------------------------------------------------------------------------- account statements
STATEMENT_LABELS = {
    # kind -> (document title, charge column, payment column, "owed" caption, party label)
    "customer": ("كشف حساب عميل", "مبيعات", "مقبوضات", "مستحق على العميل", "العميل"),
    "supplier": ("كشف حساب مورد", "مشتريات", "مدفوعات", "مستحق للمورد", "المورد"),
}


def _balance_caption(kind: str, balance: Any) -> str:
    value = Decimal(str(balance or 0))
    owed = STATEMENT_LABELS[kind][3]
    if value > 0:
        return owed
    if value < 0:
        return "رصيد دائن (دفع زائد)"
    return "الحساب مُسوّى"


def _period_label(stmt: Dict[str, Any]) -> str:
    if stmt.get("date_from") and stmt.get("date_to"):
        return f"الفترة: من {stmt['date_from']} إلى {stmt['date_to']}"
    if stmt.get("date_from"):
        return f"الفترة: من {stmt['date_from']}"
    if stmt.get("date_to"):
        return f"الفترة: حتى {stmt['date_to']}"
    return "الفترة: كل الحركات"


def build_statement_pdf(stmt: Dict[str, Any]) -> bytes:
    """stmt = schemas.Statement.model_dump(): kind, party_name, date_from/to, opening, lines[], totals, closing.
    Optional extra keys: party{phone,address}."""
    title, charge_label, pay_label, _, party_label = STATEMENT_LABELS[stmt["kind"]]
    pdf = _Pdf(f"{title} - {stmt['party_name']}")
    c = pdf.c

    # ---- ترويسة موحّدة في الوسط (مطابقة باقي المستندات): العنوان · الطرف · الفترة
    _mixed_line(c, pdf, PAGE_W / 2, pdf.y - 24, title, size=20, font="Amiri-Bold")
    _mixed_line(c, pdf, PAGE_W / 2, pdf.y - 42, f"{party_label}: {stmt['party_name']}", size=11, font="Amiri-Bold")
    _mixed_line(c, pdf, PAGE_W / 2, pdf.y - 57, _period_label(stmt), size=10.5, color=MUTED)
    pdf.y -= 70
    pdf.rule(pdf.y)
    pdf.y -= 16

    cols: List[Tuple[str, float, str]] = [
        ("التاريخ", 70, "c"),
        ("المرجع", 62, "c"),
        ("البيان", 153, "r"),
        (charge_label, 76, "c"),
        (pay_label, 76, "c"),
        ("الرصيد", 78, "c"),
    ]
    assert abs(sum(w for _, w, _ in cols) - CONTENT_W) < 1, "column widths must fill the page"
    pad = 5

    def spans() -> List[Tuple[float, float]]:
        out, x = [], RIGHT
        for _, w, _ in cols:
            out.append((x - w, x))
            x -= w
        return out

    def header() -> None:
        h = 24
        c.setFillColor(HEAD_BG)
        c.rect(LEFT, pdf.y - h, CONTENT_W, h, stroke=0, fill=1)
        for (name, _, _), (x0, x1) in zip(cols, spans()):
            pdf.text((x0 + x1) / 2, pdf.y - 16, name, font="Amiri-Bold", size=10.5, align="c", color=MUTED)  # type: ignore
        pdf.y -= h

    def row(cells: List[str], bold: bool = False, desc_lines: Optional[List[str]] = None) -> None:
        font, size, lead = ("Amiri-Bold" if bold else "Amiri"), 10.5, 14
        lines = desc_lines or [cells[2]]
        row_h = max(26, len(lines) * lead + 10)
        pdf.ensure(row_h + 4, on_new_page=header)
        base = pdf.y - 17
        for ci, ((_, _, align), (x0, x1)) in enumerate(zip(cols, spans())):
            if ci == 2:
                for li, ln in enumerate(lines):
                    pdf.text(x1 - pad, base - li * lead, ln, font=font, size=size)  # type: ignore
            elif cells[ci]:
                pdf.text((x0 + x1) / 2, base, cells[ci], font=font, size=size, align="c")  # type: ignore
        pdf.y -= row_h
        pdf.rule(pdf.y)

    header()
    row(["", "", "رصيد افتتاحي", "", "", fmt_money(stmt["opening"])], bold=True)
    desc_w = cols[2][1] - 2 * pad
    for ln in stmt["lines"]:
        charge = Decimal(str(ln["charge"] or 0))
        payment = Decimal(str(ln["payment"] or 0))
        row(
            [
                str(ln["date"]),
                ln["ref"],
                ln["description"],
                fmt_money(charge) if charge else "",
                fmt_money(payment) if payment else "",
                fmt_money(ln["balance"]),
            ],
            desc_lines=pdf.wrap(ln["description"], "Amiri", 10.5, desc_w),
        )
    if not stmt["lines"]:
        pdf.ensure(30)
        pdf.text(PAGE_W / 2, pdf.y - 20, "لا توجد حركات في هذه الفترة", size=10.5, align="c", color=MUTED)  # type: ignore
        pdf.y -= 34

    # ---- totals box
    pdf.ensure(100)
    pdf.y -= 10
    box_w, box_h = 260, 78
    c.setFillColor(HEAD_BG)
    c.roundRect(LEFT, pdf.y - box_h, box_w, box_h, 5, stroke=0, fill=1)
    y = pdf.y - 18
    for label, value, bold, color in (
        (f"إجمالي {charge_label}", fmt_money(stmt["total_charges"]), False, INK),
        (f"إجمالي {pay_label}", fmt_money(stmt["total_payments"]), False, INK),
        ("الرصيد الختامي", f"{fmt_money(stmt['closing'])} {CURRENCY}", True, ACCENT),
    ):
        font = "Amiri-Bold" if bold else "Amiri"
        pdf.text(LEFT + box_w - 10, y, label, font=font, size=11.5 if bold else 10.5)  # type: ignore
        pdf.text(LEFT + 10, y, value, font=font, size=12.5 if bold else 10.5, align="l", color=color)  # type: ignore
        y -= 21
    pdf.text(LEFT + box_w + 12, pdf.y - 18, _balance_caption(stmt["kind"], stmt["closing"]), font="Amiri-Bold", size=11, align="l", color=MUTED)
    pdf.y -= box_h + 10
    return pdf.finish()


def build_statement_xlsx(stmt: Dict[str, Any]) -> bytes:
    title, charge_label, pay_label, _, party_label = STATEMENT_LABELS[stmt["kind"]]
    rows: List[List[Tuple[str, Any]]] = [
        [("text", ""), ("text", ""), ("text", "رصيد افتتاحي"), ("text", ""), ("text", ""), ("money", stmt["opening"])]
    ]
    for ln in stmt["lines"]:
        charge, payment = Decimal(str(ln["charge"] or 0)), Decimal(str(ln["payment"] or 0))
        rows.append(
            [
                ("text", str(ln["date"])),
                ("text", ln["ref"]),
                ("text", ln["description"]),
                ("money", charge) if charge else ("text", ""),
                ("money", payment) if payment else ("text", ""),
                ("money", ln["balance"]),
            ]
        )
    rows.append(
        [
            ("text", ""),
            ("text", ""),
            ("text", f"الإجمالي — {_balance_caption(stmt['kind'], stmt['closing'])}"),
            ("money", stmt["total_charges"]),
            ("money", stmt["total_payments"]),
            ("money", stmt["closing"]),
        ]
    )
    table = ("كشف الحساب", ["التاريخ", "المرجع", "البيان", charge_label, pay_label, "الرصيد"], rows)
    return build_tables_xlsx(f"{title}: {stmt['party_name']}", _period_label(stmt), [table])
