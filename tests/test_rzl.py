import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from rzl_import import Booking, InputError, check_bytes, read_bookings, render, to_bytes

D = Decimal
EXAMPLE = Path(__file__).parent.parent / "examples" / "buchungen.csv"


def bk(**kw):
    base = dict(datum=dt.date(2025, 1, 15), konto=4120, gegenkonto=20100, seite="H", betrag=D("10000.00"),
                belegkreis="AR", belegnummer="100", text="Ausgangsrechnung", steuersatz=20, steuerart="UST")
    base.update(kw)
    b = Booking(**base)
    b.validate()
    return b


def test_pair_matches_manual_example_1():
    """RZL manual, example 1: invoice 10.000 net + 2.000 VAT on customer 20100 / revenue 4120."""
    rev, cust = render([bk()])
    assert rev[:9] == ["4120", "20100", "", "15012025", "", "EUR", "", "10000,00", "2000,00"]
    assert cust[:9] == ["20100", "4120", "", "15012025", "", "EUR", "12000,00", "", ""]
    for line in (rev, cust):
        assert len(line) == 41
        assert line[13:20] == ["AR", "100", "1", "20", "2", "", "1"]


def test_credit_note_has_negative_tax():
    """Manual example 7: credit note 1.000 net -> tax -200 on the revenue line, customer 1.200 credit."""
    rev, cust = render([bk(seite="S", betrag=D("1000.00"))])
    assert rev[6] == "1000,00" and rev[8] == "-200,00"
    assert cust[7] == "1200,00" and cust[8] == ""
    assert check_bytes(to_bytes([rev, cust])).ok


def test_reverse_charge_and_ig_acquisition():
    rc = bk(konto=7540, gegenkonto=33000, seite="S", betrag=D("20.00"), steuerart="RC", belegkreis="ER")
    ig = bk(konto=5000, gegenkonto=33001, seite="S", betrag=D("100.00"), steuerart="IG", belegkreis="ER",
            uid="DE123456788")
    lines = render([rc, ig])
    assert lines[0][8] == "4,00" and lines[0][17:19] == ["1", "05"]
    assert lines[1][7] == "20,00"  # supplier gets the net amount
    assert lines[2][17:19] == ["3", ""] and lines[2][25] == "DE123456788"
    assert lines[3][7] == "100,00"
    assert check_bytes(to_bytes(lines)).ok


def test_collective_bank_booking_per_month():
    a = bk(konto=20000, gegenkonto=2800, seite="H", betrag=D("1000.00"), steuersatz=0, steuerart="", belegkreis="BK")
    b = bk(konto=7790, gegenkonto=2800, seite="S", betrag=D("10.00"), steuersatz=0, steuerart="", belegkreis="BK",
           datum=dt.date(2025, 1, 20))
    c = bk(konto=7790, gegenkonto=2800, seite="S", betrag=D("5.00"), steuersatz=0, steuerart="", belegkreis="BK",
           datum=dt.date(2025, 2, 3))
    lines = render([a, b, c], collective_accounts=[2800])
    arts = [l[19] for l in lines]
    assert arts == ["2", "2", "5", "2", "5"]
    jan = lines[2]
    assert jan[:4] == ["2800", "0", "", "31012025"] and jan[6] == "990,00" and jan[14] == "SUMME"
    assert lines[4][7] == "5,00"
    assert check_bytes(to_bytes(lines)).ok


def test_split_with_two_rates():
    """Manual example 14b: split head on the customer with tax key/code 0 for mixed rates."""
    a = bk(konto=4120, gegenkonto=20400, betrag=D("10000.00"), steuersatz=20)
    b = bk(konto=4110, gegenkonto=20400, betrag=D("11818.18"), steuersatz=10)
    head, l1, l2 = render([a, b], split_accounts=[20400])
    assert head[:2] == ["20400", "0"] and head[19] == "4" and head[16:18] == ["0", "0"]
    assert head[6] == "25000,00"
    assert l2[8] == "1181,82"
    assert check_bytes(to_bytes([head, l1, l2])).ok


def test_example_file_renders_and_checks():
    lines = render(read_bookings(EXAMPLE), collective_accounts=[2800], split_accounts=[20000])
    rep = check_bytes(to_bytes(lines))
    assert rep.ok, rep.summary()
    assert rep.total_debit == rep.total_credit


def test_file_format():
    data = to_bytes(render([bk(text="Kontoführung; Spesen")]))
    assert data.endswith(b"\r\n") and data.count(b"\n") == data.count(b"\r\n")
    assert "Kontoführung, Spesen".encode("cp1252") in data


@pytest.mark.parametrize("kw", [dict(seite="X"), dict(steuersatz=7), dict(betrag=D("-1.00")),
                                dict(belegkreis="ABCD"), dict(steuerart="RC", steuersatz=0),
                                dict(betrag=D("1.001"))])
def test_invalid_input(kw):
    with pytest.raises(InputError):
        bk(**kw)


def test_checker_finds_errors():
    rev, cust = render([bk()])
    cust[6] = "12000,01"
    rep = check_bytes(to_bytes([rev, cust]))
    assert not rep.ok
    assert any("does not balance" in m for _, m in rep.errors)
    assert not check_bytes(b"konto;gegenkonto\r\n").ok
    assert not check_bytes(b"\xef\xbb\xbf" + to_bytes([rev])).ok
