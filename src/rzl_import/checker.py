"""Independent check of an RZL FIBU import file (booking lines).

Reads only the file. It checks the format, the tax logic per line, that every pair,
collective and split booking balances, and the overall debit/credit equality RZL verifies
on import. Use it on files from any source, not only on files written by this package.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

N_FIELDS = 41
AMOUNT = re.compile(r"-?\d{1,10},\d{2}")
RATES = {"10", "13", "20", "5", "19", "7"}  # common rates; others are reported as warnings


@dataclass
class Report:
    errors: list[tuple[int, str]] = field(default_factory=list)
    warnings: list[tuple[int, str]] = field(default_factory=list)
    lines: int = 0
    pairs: int = 0
    collectives: int = 0
    splits: int = 0
    total_debit: Decimal = Decimal("0.00")
    total_credit: Decimal = Decimal("0.00")

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        out = [
            f"lines: {self.lines} | pairs: {self.pairs} | collective bookings: {self.collectives} | splits: {self.splits}",
            f"debit (gross): {self.total_debit:.2f} | credit (gross): {self.total_credit:.2f} | "
            f"difference: {self.total_debit - self.total_credit:.2f}",
            f"errors: {len(self.errors)} | warnings: {len(self.warnings)}",
        ]
        out += [f"  ERROR line {i}: {m}" for i, m in self.errors]
        out += [f"  warning line {i}: {m}" for i, m in self.warnings]
        return "\n".join(out)


def _d(s: str) -> Decimal:
    return Decimal(s.replace(",", ".")) if s else Decimal("0.00")


def _gross(r: list[str]) -> Decimal:
    b = _d(r[6] or r[7])
    st = _d(r[8])
    if r[18] == "05" or r[17] == "3":  # reverse charge / ig. acquisition: tax not part of the amount
        return b
    return b + abs(st)


def _signed(r: list[str]) -> Decimal:
    return _gross(r) if r[6] else -_gross(r)


def check_bytes(raw: bytes) -> Report:
    rep = Report()
    err = lambda i, m: rep.errors.append((i, m))  # noqa: E731
    warn = lambda i, m: rep.warnings.append((i, m))  # noqa: E731

    if raw.startswith(b"\xef\xbb\xbf"):
        err(0, "file starts with a UTF-8 BOM (RZL expects Windows-1252)")
    if raw.count(b"\n") != raw.count(b"\r\n"):
        err(0, "line ends must be CR/LF")
    try:
        text = raw.decode("cp1252")
    except UnicodeDecodeError as e:
        err(0, f"not Windows-1252: {e}")
        return rep
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=";"))
    rep.lines = len(rows)
    if rows and rows[0] and not rows[0][0].isdigit():
        err(1, "first line looks like a header; the file must not have one")

    for i, r in enumerate(rows, 1):
        if len(r) != N_FIELDS:
            err(i, f"{len(r)} fields instead of {N_FIELDS}")
            continue
        if not re.fullmatch(r"[1-9]\d{0,8}", r[0]):
            err(i, f"account {r[0]!r}")
        if not re.fullmatch(r"\d{1,9}", r[1]):
            err(i, f"counter account {r[1]!r}")
        if r[2] and not re.fullmatch(r"[1-9]\d{0,15}", r[2]):
            err(i, f"OP number {r[2]!r}")
        try:
            dt.datetime.strptime(r[3].zfill(8), "%d%m%Y")
        except ValueError:
            err(i, f"document date {r[3]!r} (TTMMJJJJ)")
        if not re.fullmatch(r"[A-Z]{3}", r[5]):
            err(i, f"currency {r[5]!r}")
        for k in (6, 7, 8):
            if r[k] and not AMOUNT.fullmatch(r[k]):
                err(i, f"amount format in field {k + 1}: {r[k]!r}")
        if bool(_d(r[6])) == bool(_d(r[7])) and not (r[19] in "45" and r[6] == "0,00"):
            err(i, "exactly one of debit/credit must be filled")
        if r[6].startswith("-") or r[7].startswith("-"):
            warn(i, "negative debit/credit amount")
        if r[13] and not re.fullmatch(r"[A-Za-z0-9]{1,3}", r[13]):
            err(i, f"document circle {r[13]!r}")
        if len(r[14]) > 15:
            err(i, "document number longer than 15")
        if not r[15]:
            err(i, "USt-Land (field 16) is mandatory")
        if r[16] and not r[16].isdigit():
            err(i, f"USt-Schluessel {r[16]!r}")
        if r[17] not in ("", "0", "1", "2", "3", "4", "5", "6"):
            err(i, f"USt-Code {r[17]!r}")
        if r[19] not in ("1", "2", "3", "4", "5"):
            err(i, f"Buchungsart {r[19]!r}")
        for k, name in ((23, "text"), (24, "text line 2")):
            if len(r[k]) > 40:
                err(i, f"{name} longer than 40")
        if r[25] and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{2,12}", r[25]):
            err(i, f"UID {r[25]!r}")
        if len(r[31]) > 19:
            err(i, "external document number longer than 19")

        # tax logic of a single line
        b, st, schl, code, sond = _d(r[6] or r[7]), _d(r[8]), r[16], r[17], r[18]
        if st and schl.isdigit() and int(schl) > 0 and schl != "6":
            expect = (b * int(schl) / 100).quantize(Decimal("0.01"))
            if abs(abs(st) - expect) > Decimal("0.01"):
                err(i, f"tax {st} does not match {b} x {schl} %")
        if st and (not schl or schl == "0"):
            err(i, "tax amount without tax key")
        if schl and schl.isdigit() and schl not in RATES | {"0", "6"}:
            warn(i, f"unusual tax key {schl}")
        if sond == "05" and code != "1":
            err(i, "reverse charge (Sondercode 05) needs USt-Code 1")
        if st < 0:
            natural = {"1": "S", "3": "S", "2": "H"}.get(code)
            if natural and ("S" if r[6] else "H") == natural:
                err(i, "negative tax on the natural side (only credit notes have negative tax)")

    if rep.errors and any(i == 0 or "fields instead" in m for i, m in rep.errors):
        return rep  # structure broken, balance checks would be noise

    # balance per booking group
    i = 0
    while i < len(rows):
        r = rows[i]
        art = r[19]
        if art == "1":
            if i + 1 >= len(rows) or rows[i + 1][19] != "1":
                err(i + 1, "pair without counter line")
                i += 1
                continue
            s = rows[i + 1]
            if not (r[0] == s[1] and r[1] == s[0] and r[3] == s[3] and r[14] == s[14]):
                err(i + 1, "counter line does not match (accounts, date, document number)")
            if _signed(r) + _signed(s):
                err(i + 1, f"pair does not balance: {_signed(r)} vs {_signed(s)}")
            if s[8]:
                err(i + 2, "counter line must not carry a tax amount")
            rep.pairs += 1
            i += 2
        elif art == "2":
            j, tot, acc = i, Decimal("0.00"), r[1]
            while j < len(rows) and rows[j][19] == "2":
                if rows[j][1] != acc:
                    err(j + 1, f"collective line with counter account {rows[j][1]}, expected {acc}")
                tot += _signed(rows[j])
                j += 1
            if j >= len(rows) or rows[j][19] != "5":
                err(j, "collective booking without closing line (Buchungsart 5)")
                i = j
                continue
            head = rows[j]
            if head[0] != acc or head[1] not in ("", "0"):
                err(j + 1, f"closing line must be on account {acc} with counter account 0")
            if _signed(head) + tot:
                err(j + 1, f"collective booking does not balance: lines {tot}, closing {_signed(head)}")
            rep.collectives += 1
            i = j + 1
        elif art == "4":
            j, tot = i + 1, Decimal("0.00")
            while j < len(rows) and rows[j][19] == "3":
                if rows[j][1] != r[0]:
                    err(j + 1, f"split line counter account {rows[j][1]}, expected {r[0]}")
                tot += _signed(rows[j])
                j += 1
            if j == i + 1:
                err(i + 1, "split head without lines")
            if r[1] not in ("", "0"):
                err(i + 1, "split head must have counter account 0")
            if _signed(r) + tot:
                err(i + 1, f"split does not balance: head {_signed(r)}, lines {tot}")
            rep.splits += 1
            i = j
        else:
            err(i + 1, f"Buchungsart {art} outside of a group")
            i += 1

    rep.total_debit = sum((_gross(r) for r in rows if _d(r[6])), Decimal("0.00"))
    rep.total_credit = sum((_gross(r) for r in rows if _d(r[7])), Decimal("0.00"))
    if rep.total_debit != rep.total_credit:
        err(0, f"debit {rep.total_debit} != credit {rep.total_credit} (RZL rejects the file)")
    return rep


def check_file(path: str | Path) -> Report:
    return check_bytes(Path(path).read_bytes())
