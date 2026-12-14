"""Booking model and reading of the simple input CSV."""
from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable

CENT = Decimal("0.01")

# Tax kinds accepted in the input file (column "steuerart").
#   ""   no tax (e.g. payment to a supplier/customer account, bank fees)
#   VST  input tax (Vorsteuer)                 -> USt-Code 1
#   UST  output tax (Umsatzsteuer / MWSt)      -> USt-Code 2
#   IG   intra-community acquisition (ig. Erwerb, Erwerbsteuer) -> USt-Code 3
#   RC   reverse charge with input tax deduction -> USt-Code 1, Sondercode 05
TAX_KINDS = {"", "VST", "UST", "IG", "RC"}
RATES = {0, 10, 13, 20}

INPUT_COLUMNS = [
    "datum", "konto", "gegenkonto", "seite", "betrag", "steuersatz", "steuerart",
    "belegkreis", "belegnummer", "text", "text2", "fremdbelegnummer", "uid", "kostenstelle",
]
REQUIRED = ["datum", "konto", "gegenkonto", "seite", "betrag", "belegkreis", "belegnummer", "text"]


class InputError(ValueError):
    """Raised for invalid rows in the input file."""


def q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def parse_amount(s: str) -> Decimal:
    s = s.strip().replace(" ", "")
    if "," in s:  # 1.234,56 -> 1234.56
        s = s.replace(".", "").replace(",", ".")
    return Decimal(s)


def parse_date(s: str) -> dt.date:
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise InputError(f"unknown date format: {s!r} (use YYYY-MM-DD or DD.MM.YYYY)")


@dataclass
class Booking:
    """One business transaction as entered by the user.

    ``betrag`` is the amount on ``konto``: net if a tax kind is given, otherwise the full amount.
    ``seite`` is the side of ``konto``: "S" (Soll/debit) or "H" (Haben/credit).
    """

    datum: dt.date
    konto: int
    gegenkonto: int
    seite: str
    betrag: Decimal
    belegkreis: str
    belegnummer: str
    text: str
    steuersatz: int = 0
    steuerart: str = ""
    text2: str = ""
    fremdbelegnummer: str = ""
    uid: str = ""
    kostenstelle: str = ""
    line_no: int = field(default=0, compare=False)

    # ---- derived tax values -------------------------------------------------
    @property
    def ust_code(self) -> str:
        return {"": "", "VST": "1", "UST": "2", "IG": "3", "RC": "1"}[self.steuerart]

    @property
    def sondercode(self) -> str:
        return "05" if self.steuerart == "RC" else ""

    @property
    def natural_side(self) -> str | None:
        """Side on which tax is positive: input tax/acquisition on debit, output tax on credit."""
        return {"1": "S", "3": "S", "2": "H"}.get(self.ust_code)

    @property
    def steuer(self) -> Decimal:
        """Tax amount for field 9 (negative for credit notes / reversals)."""
        if not self.steuerart or self.steuersatz == 0:
            return Decimal("0.00")
        st = q(self.betrag * self.steuersatz / 100)
        if self.natural_side and self.seite != self.natural_side:
            st = -st
        return st

    @property
    def tax_outside_gross(self) -> bool:
        """Reverse charge and ig. acquisition: tax is not part of the amount paid."""
        return self.steuerart in ("RC", "IG")

    @property
    def brutto(self) -> Decimal:
        """Amount on the counter account."""
        if self.tax_outside_gross:
            return self.betrag
        return self.betrag + abs(self.steuer)

    def validate(self) -> None:
        where = f"line {self.line_no}" if self.line_no else "booking"
        if self.seite not in ("S", "H"):
            raise InputError(f"{where}: seite must be S or H, got {self.seite!r}")
        if self.steuerart not in TAX_KINDS:
            raise InputError(f"{where}: steuerart must be one of {sorted(TAX_KINDS)}")
        if self.steuersatz not in RATES:
            raise InputError(f"{where}: steuersatz must be one of {sorted(RATES)}")
        if self.steuerart in ("IG", "RC") and self.steuersatz == 0:
            raise InputError(f"{where}: {self.steuerart} needs a tax rate")
        if self.betrag <= 0:
            raise InputError(f"{where}: betrag must be positive; use seite to book a credit note")
        if self.betrag != q(self.betrag):
            raise InputError(f"{where}: betrag has more than 2 decimals")
        if not 1 <= self.konto <= 999_999_999 or not 0 <= self.gegenkonto <= 999_999_999:
            raise InputError(f"{where}: account numbers must be 1..999999999")
        if not self.belegkreis or len(self.belegkreis) > 3 or not self.belegkreis.isalnum():
            raise InputError(f"{where}: belegkreis must be 1-3 letters/digits")
        if len(self.belegnummer) > 15:
            raise InputError(f"{where}: belegnummer longer than 15 characters")
        if not self.text:
            raise InputError(f"{where}: text is required")
        if self.kostenstelle and not (self.kostenstelle.isdigit() and 1 <= int(self.kostenstelle) <= 9_999_999):
            raise InputError(f"{where}: kostenstelle must be 1..9999999")


def read_bookings(path: str | Path, encoding: str = "utf-8-sig") -> list[Booking]:
    """Read the semicolon separated input CSV (with header row)."""
    with open(path, encoding=encoding, newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter=";"))
    return list(bookings_from_rows(rows))


def bookings_from_rows(rows: Iterable[dict]) -> Iterable[Booking]:
    for i, row in enumerate(rows, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        missing = [c for c in REQUIRED if not row.get(c)]
        if missing:
            raise InputError(f"line {i}: missing {', '.join(missing)}")
        unknown = set(row) - set(INPUT_COLUMNS)
        if unknown:
            raise InputError(f"line {i}: unknown column(s) {', '.join(sorted(unknown))}")
        b = Booking(
            datum=parse_date(row["datum"]),
            konto=int(row["konto"]),
            gegenkonto=int(row["gegenkonto"]),
            seite=row["seite"].upper(),
            betrag=parse_amount(row["betrag"]),
            steuersatz=int(row.get("steuersatz") or 0),
            steuerart=row.get("steuerart", "").upper(),
            belegkreis=row["belegkreis"],
            belegnummer=row["belegnummer"],
            text=row["text"],
            text2=row.get("text2", ""),
            fremdbelegnummer=row.get("fremdbelegnummer", ""),
            uid=row.get("uid", "").replace(" ", "").upper(),
            kostenstelle=row.get("kostenstelle", ""),
            line_no=i,
        )
        b.validate()
        yield b
