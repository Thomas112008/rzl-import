"""Command line interface: ``rzl-import render`` and ``rzl-import check``."""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .checker import check_bytes, check_file
from .model import InputError, read_bookings
from .writer import render, to_bytes


def _accounts(s: str) -> list[int]:
    return [int(x) for x in s.split(",") if x.strip()] if s else []


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="rzl-import", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("render", help="bookings CSV -> RZL import file")
    r.add_argument("input", help="bookings CSV (semicolon, UTF-8, header row)")
    r.add_argument("-o", "--output", required=True, help="RZL import file to write")
    r.add_argument("--collective", default="", metavar="ACCOUNTS",
                   help="comma separated accounts booked as one collective booking per month, e.g. the bank account")
    r.add_argument("--split", default="", metavar="ACCOUNTS",
                   help="comma separated accounts whose bookings are grouped into split bookings per document")
    r.add_argument("--closing-text", default="Sammelbuchung {konto} {mm}/{yy}",
                   help="text of the closing line of collective bookings")

    c = sub.add_parser("check", help="check an RZL import file")
    c.add_argument("file")

    a = p.parse_args(argv)
    if a.cmd == "render":
        try:
            lines = render(read_bookings(a.input), _accounts(a.collective), _accounts(a.split), a.closing_text)
            data = to_bytes(lines)
        except InputError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        rep = check_bytes(data)
        if not rep.ok:
            print(rep.summary(), file=sys.stderr)
            print("not written: the generated file did not pass the check", file=sys.stderr)
            return 1
        with open(a.output, "wb") as fh:
            fh.write(data)
        print(rep.summary())
        return 0
    rep = check_file(a.file)
    print(rep.summary())
    return 0 if rep.ok else 1
