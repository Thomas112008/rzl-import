"""Render bookings into the RZL FIBU import format (booking lines, Euro version).

Format (RZL "Handbuch Datenimport", chapter 2): semicolon separated, Windows-1252,
CR/LF line ends, 41 positional fields, no header row.

Supported booking types (field 20 "Buchungsart"):
  1  line + counter line   (one pair per booking, e.g. invoices)
  2  line of a collective booking + 5 closing line on the collective account (e.g. bank per month)
  3  line of a split booking  + 4 head line on the split account (e.g. one invoice, several accounts)
"""
from __future__ import annotations

import calendar
import datetime as dt
from collections import OrderedDict
from decimal import Decimal
from pathlib import Path
from typing import Iterable, Sequence

from .model import Booking, InputError

N_FIELDS = 41
ENCODING = "cp1252"


def fmt_amount(x: Decimal) -> str:
    return f"{x:.2f}".replace(".", ",")


def fmt_date(d: dt.date) -> str:
    return d.strftime("%d%m%Y")


def clean_text(s: str, limit: int = 40) -> str:
    s = s.replace(";", ",").replace("\r", " ").replace("\n", " ").strip()
    try:
        s.encode(ENCODING)
    except UnicodeEncodeError as e:
        raise InputError(f"text {s!r} contains characters not available in Windows-1252") from e
    return s[:limit].rstrip()


def _line(konto, gegen, datum, *, soll=None, haben=None, steuer=None, belegkreis="", belegnummer="",
          schl="", code="", sonder="", art="1", text="", text2="", uid="", fremdbeleg="", kst="") -> list[str]:
    f = [""] * N_FIELDS
    f[0] = str(konto)
    f[1] = str(gegen)
    f[3] = fmt_date(datum)
    f[5] = "EUR"
    if soll:
        f[6] = fmt_amount(soll)
    if haben:
        f[7] = fmt_amount(haben)
    if steuer:
        f[8] = fmt_amount(steuer)
    f[12] = kst
    f[13] = belegkreis
    f[14] = belegnummer
    f[15] = "1"  # USt-Land Austria
    f[16] = schl
    f[17] = code
    f[18] = sonder
    f[19] = art
    f[23] = clean_text(text)
    f[24] = clean_text(text2)
    f[25] = uid
    f[31] = fremdbeleg
    return f


def _tax_fields(b: Booking) -> tuple[str, str, str]:
    if not b.steuerart:
        return "", "", ""
    return str(b.steuersatz), b.ust_code, b.sondercode


def _fremdbeleg(b: Booking) -> str:
    v = "".join(ch for ch in b.fremdbelegnummer if ch.isalnum())
    if len(v) > 19:
        raise InputError(f"line {b.line_no}: fremdbelegnummer longer than 19 characters")
    return v


def _side(amount: Decimal, side: str) -> dict:
    return {"soll": amount} if side == "S" else {"haben": amount}


def _flip(side: str) -> str:
    return "H" if side == "S" else "S"


def render_pair(b: Booking) -> list[list[str]]:
    """Buchungsart 1: line on konto (net + tax) and counter line (gross, no tax)."""
    schl, code, sonder = _tax_fields(b)
    common = dict(belegkreis=b.belegkreis, belegnummer=b.belegnummer, schl=schl, code=code, sonder=sonder,
                  art="1", text=b.text, text2=b.text2, uid=b.uid, fremdbeleg=_fremdbeleg(b))
    return [
        _line(b.konto, b.gegenkonto, b.datum, steuer=b.steuer, kst=b.kostenstelle,
              **_side(b.betrag, b.seite), **common),
        _line(b.gegenkonto, b.konto, b.datum, **_side(b.brutto, _flip(b.seite)), **common),
    ]


def render_collective(account: int, bookings: Sequence[Booking], closing_text: str) -> list[list[str]]:
    """Buchungsart 2 lines (counter account = collective account) + Buchungsart 5 closing line."""
    out = []
    net = Decimal("0.00")  # positive = debit on the collective account
    for b in sorted(bookings, key=lambda x: (x.datum, x.line_no)):
        schl, code, sonder = _tax_fields(b)
        out.append(_line(b.konto, account, b.datum, steuer=b.steuer, belegkreis=b.belegkreis,
                         belegnummer=b.belegnummer, schl=schl, code=code, sonder=sonder, art="2",
                         text=b.text, text2=b.text2, uid=b.uid, fremdbeleg=_fremdbeleg(b),
                         kst=b.kostenstelle, **_side(b.betrag, b.seite)))
        net += b.brutto if b.seite == "H" else -b.brutto
    last = bookings[0].datum
    last = last.replace(day=calendar.monthrange(last.year, last.month)[1])
    head_side = "S" if net >= 0 else "H"
    out.append(_line(account, 0, last, belegkreis=bookings[0].belegkreis, belegnummer="SUMME",
                     schl="0", code="0", sonder="0", art="5", text=closing_text,
                     **_side(abs(net) or Decimal("0.00"), head_side)))
    if net == 0:  # RZL needs an amount field; a zero sum is written explicitly
        out[-1][6] = "0,00"
    return out


def render_split(account: int, bookings: Sequence[Booking]) -> list[list[str]]:
    """Buchungsart 4 head line on the split account + Buchungsart 3 lines."""
    first = bookings[0]
    if any(b.datum != first.datum for b in bookings):
        raise InputError(f"split {first.belegkreis} {first.belegnummer}: all lines need the same date")
    lines = []
    total = Decimal("0.00")  # positive = split account on debit
    for b in bookings:
        schl, code, sonder = _tax_fields(b)
        lines.append(_line(b.konto, account, b.datum, steuer=b.steuer, belegkreis=b.belegkreis,
                           belegnummer=b.belegnummer, schl=schl, code=code, sonder=sonder, art="3",
                           text=b.text, text2=b.text2, uid=b.uid, fremdbeleg=_fremdbeleg(b),
                           kst=b.kostenstelle, **_side(b.betrag, b.seite)))
        total += b.brutto if b.seite == "H" else -b.brutto
    keys = {_tax_fields(b)[:2] for b in bookings}
    schl, code = keys.pop() if len(keys) == 1 else ("0", "0")
    head = _line(account, 0, first.datum, belegkreis=first.belegkreis, belegnummer=first.belegnummer,
                 schl=schl or "0", code=code or "0", sonder="0", art="4", text=first.text,
                 uid=first.uid, fremdbeleg=_fremdbeleg(first),
                 **_side(abs(total), "S" if total >= 0 else "H"))
    return [head] + lines


def render(bookings: Iterable[Booking], collective_accounts: Iterable[int] = (),
           split_accounts: Iterable[int] = (), closing_text: str = "Sammelbuchung {konto} {mm}/{yy}") -> list[list[str]]:
    """Turn bookings into RZL lines.

    * bookings whose ``gegenkonto`` is a collective account (e.g. the bank account) are grouped into
      one collective booking per account, document circle and month;
    * bookings whose ``gegenkonto`` is a split account are grouped by document circle and number into
      one split booking each;
    * everything else becomes a pair (line + counter line).
    """
    collective = set(collective_accounts)
    split = set(split_accounts)
    if collective & split:
        raise InputError("an account cannot be both collective and split account")
    pairs: list[list[str]] = []
    coll: "OrderedDict[tuple, list[Booking]]" = OrderedDict()
    splits: "OrderedDict[tuple, list[Booking]]" = OrderedDict()
    for b in bookings:
        if b.gegenkonto in collective:
            coll.setdefault((b.gegenkonto, b.belegkreis, b.datum.year, b.datum.month), []).append(b)
        elif b.gegenkonto in split:
            splits.setdefault((b.gegenkonto, b.belegkreis, b.belegnummer), []).append(b)
        else:
            if b.gegenkonto == 0:
                raise InputError(f"line {b.line_no}: gegenkonto 0 is only allowed for collective/split heads")
            pairs += render_pair(b)
    out = pairs
    for (acc, _bk, _nr), bs in splits.items():
        out += render_split(acc, bs)
    for (acc, _bk, y, m), bs in sorted(coll.items(), key=lambda kv: (kv[0][0], kv[0][2], kv[0][3], kv[0][1])):
        text = closing_text.format(konto=acc, mm=f"{m:02d}", yy=str(y)[2:], yyyy=y)
        out += render_collective(acc, bs, text)
    return out


def to_bytes(lines: Sequence[Sequence[str]]) -> bytes:
    return ("".join(";".join(f) + "\r\n" for f in lines)).encode(ENCODING, errors="strict")


def write(lines: Sequence[Sequence[str]], path: str | Path) -> None:
    Path(path).write_bytes(to_bytes(lines))
