# rzl-import

Erzeugt und prüft **Importdateien für RZL FIBU** (Buchungszeilen nach der RZL-Datenimport-Schnittstelle) aus einer einfachen Buchungsliste.

Viele österreichische Steuerkanzleien buchen mit RZL. Wer seine Buchungen selbst vorkontiert (z. B. aus Bankumsätzen, Plattform-Abrechnungen oder einem eigenen Belegregister), kann sie damit als fertige Importdatei an die Kanzlei liefern, statt sie dort abtippen zu lassen.

*English: Python library and CLI that turns a simple bookings CSV into an import file for the Austrian accounting software RZL FIBU, and independently validates such files (format, tax logic, balanced bookings, debit/credit equality).*

> Kein offizielles Produkt der RZL Software GmbH. „RZL“ ist eine Marke der RZL Software GmbH. Formatgrundlage ist das öffentlich verfügbare [Handbuch Datenimport FIBU](https://rzlsoftware.at/fileadmin/user_upload/PDF_Schnittstelle/RZL_FIBU_Import_Schnittstelle.pdf). Importdateien vor dem Echtimport immer mit dem **Probelauf** in RZL und mit der Kanzlei abstimmen (Kontenplan, Belegkreise, Steuercodes).

## Was es kann

- **Paare** (Buchungsart 1): Buchungszeile + Gegenbuchung, z. B. Eingangs- und Ausgangsrechnungen. Netto + Steuer auf dem Sachkonto, Brutto auf dem Gegenkonto.
- **Sammelbuchungen** (Buchungsart 2 + 5): z. B. das Bankbuch – je Konto, Belegkreis und Monat eine Sammelbuchung mit Abschlusszeile zum Monatsletzten.
- **Splitbuchungen** (Buchungsart 4 + 3): eine Rechnung auf mehrere Erlös- oder Aufwandskonten, auch mit gemischten Steuersätzen.
- **Steuerfälle**: Vorsteuer, Umsatzsteuer (10/13/20 %), **innergemeinschaftlicher Erwerb** (USt-Code 3), **Reverse Charge** mit VSt-Abzug (Sondercode 05), Gutschriften mit negativem Steuerbetrag, steuerfreie Zeilen mit Schlüssel 0.
- **Prüfung** (`rzl-import check`), unabhängig vom Erzeuger: 41 Felder, Windows-1252, CR/LF, keine Kopfzeile, Betragsformat, Steuer = Betrag × Satz, Ausgleich jedes Paares, jeder Sammel- und Splitbuchung, Summengleichheit Soll = Haben. Funktioniert auch für Dateien aus anderen Quellen.

Nicht (noch nicht) unterstützt: Fremdwährung, OP-Nummern, Skonto/Zahlungsfristen, Belegpfade, OSS-Korrekturen, Personenkonten-Stammdaten. Pull Requests willkommen.

## Installation

```bash
pip install git+https://github.com/Thomas112008/rzl-import
```

Keine Abhängigkeiten außer Python ≥ 3.10.

## Verwendung

```bash
rzl-import render examples/buchungen.csv -o Importdatei.csv --collective 2800 --split 20000
rzl-import check Importdatei.csv
```

- `--collective 2800` – alle Buchungen mit Gegenkonto 2800 (Bank) werden je Monat zu einer Sammelbuchung.
- `--split 20000` – alle Buchungen mit Gegenkonto 20000 werden je Belegkreis + Belegnummer zu einer Splitbuchung.
- `render` prüft die erzeugte Datei selbst und schreibt sie nur, wenn die Prüfung fehlerfrei ist.

Als Bibliothek:

```python
from rzl_import import read_bookings, render, to_bytes, check_bytes

lines = render(read_bookings("buchungen.csv"), collective_accounts=[2800])
data = to_bytes(lines)
assert check_bytes(data).ok
```

## Eingabeformat

Semikolon-CSV, UTF-8, mit Kopfzeile. Eine Zeile je Geschäftsfall, **aus Sicht des Kontos**:

| Spalte | Pflicht | Inhalt |
|---|---|---|
| `datum` | ja | `2026-01-31` oder `31.01.2026` |
| `konto` | ja | Sach- oder Personenkonto |
| `gegenkonto` | ja | Gegenkonto (Kreditor, Debitor, Bank …) |
| `seite` | ja | `S` (Soll) oder `H` (Haben) – Seite von `konto` |
| `betrag` | ja | positiv; **netto**, wenn eine Steuerart angegeben ist, sonst der volle Betrag. `1.234,56` oder `1234.56` |
| `steuersatz` | | `0`, `10`, `13`, `20` |
| `steuerart` | | leer, `VST`, `UST`, `IG` (ig. Erwerb), `RC` (Reverse Charge) |
| `belegkreis` | ja | 1–3 Zeichen, z. B. `ER`, `AR`, `BK` – mit der Kanzlei abstimmen |
| `belegnummer` | ja | max. 15 Zeichen |
| `text` | ja | Buchungstext (wird auf 40 Zeichen gekürzt, `;` wird zu `,`) |
| `text2` | | zweite Textzeile |
| `fremdbelegnummer` | | Rechnungsnummer des Lieferanten (nur Buchstaben/Ziffern, max. 19) |
| `uid` | | UID-Nummer, z. B. bei ig. Erwerb |
| `kostenstelle` | | Kostenstellen-Nummer |

Gutschriften und Stornos: einfach die Seite umdrehen (z. B. Aufwand im Haben). Der Steuerbetrag wird dann automatisch negativ, wie RZL es verlangt.

Siehe [`examples/buchungen.csv`](examples/buchungen.csv) – alle Daten darin sind erfunden.

## Wichtige Hinweise

- RZL bucht keine Gegenseite automatisch (außer auf den Sammelkonten für Debitoren, Kreditoren, Vorsteuer und Umsatzsteuer) – jede Buchung braucht beide Seiten. Genau das erledigt dieses Tool.
- Konten müssen im Kontenplan des Klienten angelegt sein, sonst stoppt der Import.
- Welche Konten eine USt-Verankerung haben und welche Steuercodes eine Kanzlei erwartet, ist kanzleiabhängig.
- Keine Steuer- oder Rechtsberatung. Verwendung auf eigenes Risiko (siehe Lizenz).

## Entwicklung

```bash
pip install -e '.[test]'
pytest
```

## Lizenz

MIT – siehe [LICENSE](LICENSE).
