import io

import pytest

from tollbane import leaks, reader
from tollbane.db import Store
from tollbane.reader import StatementError, parse_amount, read_csv, read_statement


def store_with(tmp_path, text):
    s = Store(tmp_path / "t.db")
    reader.save(s, read_csv(text.encode(), "USD", "DMY"))
    return s


def csv_of(*rows):
    return "Date,Description,Amount\n" + "\n".join(rows)


def test_amounts():
    assert parse_amount("-1,250.00") == (125000, -1)
    assert parse_amount("(12.5)") == (1250, -1)
    assert parse_amount("₦4,500.00") == (450000, 0)
    assert parse_amount("9.99 CR") == (999, 1)
    assert parse_amount("n/a") is None


def test_money_in_is_ignored_and_card_numbers_are_hidden():
    st = read_csv(csv_of("2026-01-01,TAXI 4111 1111 1111 1111,-5.00", "2026-01-02,SALARY,900.00").encode(), "USD", "DMY")
    assert len(st.rows) == 1
    assert "4111 1111" not in st.rows[0].raw and "****1111" in st.rows[0].raw


def test_debit_and_credit_columns_and_naira():
    st = read_csv("Transaction Date;Narration;Debit;Credit;Balance\n28/11/2026;STREAMBOX;4.500,00;;1\n".replace("4.500,00", "4,500.00").encode()
                  + b"29/11/2026;SALARY;;900.00;1\n", "NGN", "DMY")
    assert [(r.date, r.cents, r.currency) for r in st.rows] == [("2026-11-28", 450000, "NGN")]


def test_dates():
    us = read_csv(csv_of("12/31/2026,A SHOP,-1.00", "01/02/2026,B SHOP,-1.00").encode(), "USD", "DMY")
    assert [r.date for r in us.rows] == ["2026-12-31", "2026-01-02"] and not us.notes
    unclear = read_csv(csv_of("01/02/2026,A SHOP,-1.00").encode(), "USD", "DMY")
    assert "two ways" in unclear.notes[0]
    with pytest.raises(StatementError):
        read_csv(csv_of("31/12/2026,A,-1.00", "12/31/2026,B,-1.00").encode(), "USD", "DMY")


def test_unreadable_lines_are_counted():
    assert read_csv(csv_of("2026-01-01,A SHOP,-1.00", "2026-01-02,B SHOP,oops").encode(), "USD", "DMY").skipped == 1


@pytest.mark.parametrize("name,data", [("a.csv", b"hello"), ("a.exe", b"MZ"), ("a.pdf", b"%PDF-1.4 broken")])
def test_bad_files_get_a_friendly_error(name, data):
    with pytest.raises(StatementError):
        read_statement(name, data)


def make_pdf(lines):
    from reportlab.pdfgen import canvas
    out = io.BytesIO()
    c = canvas.Canvas(out)
    for i, line in enumerate(lines):
        c.drawString(40, 800 - 16 * i, line)
    c.save()
    return out.getvalue()


def test_pdf_uses_the_balance_to_tell_in_from_out():
    st = read_statement("s.pdf", make_pdf([
        "My Bank statement for Ada Obi, page 1", "28/11/2026 FITGYM 0423 40.00 960.00",
        "29/11/2026 ACME WAGES 500.00 1,460.00", "30/11/2026 STREAMBOX 12.99 1,447.01"]))
    assert [r.company for r in st.rows] == ["Fitgym", "Streambox"]


def test_ai_rows_must_exist_in_the_statement():
    class AI:
        def extract_charges(self, text):
            row = {"date": "2026-11-28", "description": "FITGYM", "amount": "40.00", "currency": "USD"}
            return [{**row, "source_line": "Nov 28 2026 | FITGYM | 40.00"},
                    {**row, "source_line": "Nov 29 2026 | INVENTED | 40.00"},
                    {**row, "amount": "99.00", "source_line": "Nov 28 2026 | FITGYM | 40.00"}]
    st = read_statement("s.pdf", make_pdf(["A strange statement layout nobody has seen", "Nov 28 2026 | FITGYM | 40.00"]), ai=AI())
    assert len(st.rows) == 1 and st.skipped == 2


def test_same_statement_twice_adds_nothing(tmp_path):
    text = csv_of("2026-01-01,A SHOP,-1.00", "2026-01-01,A SHOP,-1.00")
    s = store_with(tmp_path, text)
    assert s.one("SELECT count(*) c FROM charges")["c"] == 2        # two real charges on one day are kept
    assert reader.save(s, read_csv(text.encode(), "USD", "DMY")) == 0


def kinds(s):
    return sorted(f["kind"] for f in leaks.scan(s))


def test_each_leak(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir(); (tmp_path / "c").mkdir()
    rise = store_with(tmp_path / "a", csv_of("2026-10-05,BOXTV,-10.00", "2026-11-05,BOXTV,-10.00", "2026-12-05,BOXTV,-14.00"))
    assert kinds(rise) == ["price_rise", "still_using"]
    assert kinds(rise) == []                                         # reported once
    trial = store_with(tmp_path / "b", csv_of("2026-11-10,NOTEAPP,-0.00", "2026-11-24,NOTEAPP,-29.00"))
    assert kinds(trial) == ["still_using", "trial"]
    double = store_with(tmp_path / "c", csv_of("2026-10-15,TUNES,-9.99", "2026-11-15,TUNES,-9.99", "2026-11-16,TUNES,-9.99"))
    assert kinds(double) == ["duplicate", "still_using"]


@pytest.mark.parametrize("rows", [
    ["2026-10-03,GREEN GROCER,-54.20", "2026-10-31,GREEN GROCER,-61.75", "2026-11-29,GREEN GROCER,-48.10"],
    ["2026-10-03,CAFE,-4.00", "2026-10-05,CAFE,-4.00", "2026-10-19,CAFE,-4.00"],
    ["2026-10-03,SHOE SHOP,-80.00"],
])
def test_ordinary_shopping_is_not_a_subscription(tmp_path, rows):
    assert kinds(store_with(tmp_path, csv_of(*rows))) == []


def test_small_moves_are_not_a_price_rise(tmp_path):
    assert kinds(store_with(tmp_path, csv_of("2026-10-05,BOXTV,-10.00", "2026-11-05,BOXTV,-10.20"))) == ["still_using"]


def test_a_plan_that_already_stopped_is_left_alone(tmp_path):
    assert kinds(store_with(tmp_path, csv_of("2026-01-05,OLD,-10.00", "2026-02-05,OLD,-10.00", "2026-12-05,SHOE SHOP,-80.00"))) == []


def test_a_legal_ending_is_not_part_of_the_name():
    from tollbane.reader import company_of
    assert company_of("Spotify AB")[1] == company_of("Spotify")[1] == company_of("SPOTIFY LIMITED")[1] == "spotify"
