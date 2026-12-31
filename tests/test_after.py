"""After a cancellation: a charge under another name must never be passed over."""
import io
import zipfile

import pytest

from test_alerts import approve, asked
from test_gmail import build, google  # noqa: F401
from tollbane import after, evidence, reader
from tollbane.db import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "a.db")


def cancelled(store, company="Notely", cents=2400000, currency="NGN", next_bill="2026-12-24", at="2026-12-29", by="user", biller="apple", period=365):
    key = company.lower().replace(" ", "")
    i = store.run("INSERT INTO subscriptions(company_key,company,cents,currency,period_days,last_charge,next_bill,status,requested_at,confirmed_at,confirmed_by) VALUES(?,?,?,?,?,'2026-11-24',?,'cancelled',?,?,?)",
                  key, company, cents, currency, period, next_bill, at + "T09:00:00Z", at + "T10:00:00Z", by).lastrowid
    if biller:
        store.run("INSERT INTO clues VALUES(?,'biller',?,'2026-11-24')", key, biller)
    return i


def statement(store, *rows, currency="NGN", first="2026-12-20"):
    lines = "".join(f"{day},{name},-{amount}\n" for day, name, amount in ((first, f"CAFE {chr(64 + int(first[5:7]))}X", "3.00"), *rows))
    reader.save(store, reader.read_statement("s.csv", ("Date,Description,Amount\n" + lines).encode(), currency, "DMY"))
    return after.scan(store)


def kind(store, i):
    return after.state(store, store.sub(i))["kind"]


@pytest.mark.parametrize("name", ["APPLE.COM/BILL", "APPLE.COM/BILL ITUNES.COM", "POS PURCHASE APPLE.COM/BILL IE", "ITUNES.COM/BILL", "NOTELY AI", "NOTELY PREMIUM"])
def test_a_charge_under_another_name_is_asked_about(store, name):
    i = cancelled(store)
    found = statement(store, ("2027-01-03", name, "24000.00"), ("2027-01-10", "SHOP", "5.00"))
    assert [f["kind"] for f in found] == ["maybe_late"] and kind(store, i) == "ask"
    assert after.scan(store) == []                        # asked once, but it stays open
    assert kind(store, i) == "ask"


def test_yes_makes_it_a_charge_after_cancelling(store):
    i = cancelled(store)
    statement(store, ("2027-01-03", "APPLE.COM/BILL", "24000.00"))
    after.answer(store, store.sub(i), after.question(store, store.sub(i)), True)
    found = after.scan(store)
    assert [f["kind"] for f in found] == ["after_cancel"] and "was cancelled on" in found[0]["text"]
    assert kind(store, i) == "again"
    letter = evidence.dispute_letter(store, store.sub(i), "Ada")
    assert "APPLE.COM/BILL" in letter and "it confirmed" not in letter


def test_no_clears_that_charge_but_not_the_next_one_from_the_store(store):
    i = cancelled(store)
    statement(store, ("2027-01-03", "APPLE.COM/BILL", "24000.00"))
    after.answer(store, store.sub(i), after.question(store, store.sub(i)), False)
    after.scan(store)
    assert kind(store, i) == "clean"
    assert [f["kind"] for f in statement(store, ("2027-02-03", "APPLE.COM/BILL", "24000.00"), first="2027-01-20") if f["sub_id"] == i] == ["maybe_late"]


def test_no_to_another_company_is_remembered(store):
    i = cancelled(store)
    statement(store, ("2027-01-03", "NOTELY FOODS", "900.00"))
    after.answer(store, store.sub(i), after.question(store, store.sub(i)), False)
    assert not [f for f in statement(store, ("2027-01-25", "NOTELY FOODS", "9000.00"), first="2027-01-20") if f["sub_id"] == i] and kind(store, i) == "clean"


def test_a_charge_just_before_it_was_marked_cancelled_is_not_hidden(store):
    i = cancelled(store)
    statement(store, ("2026-12-24", "APPLE.COM/BILL", "24000.00"), ("2027-01-10", "SHOP", "5.00"))
    assert kind(store, i) == "ask"
    after.answer(store, store.sub(i), after.question(store, store.sub(i)), True)
    assert after.scan(store) == [] and "just before it was cancelled" in after.state(store, store.sub(i))["text"]


def test_other_payments_are_left_alone(store):
    i = cancelled(store)
    assert statement(store, ("2027-01-03", "APPLE.COM/BILL", "1300.00"), ("2027-01-04", "GOOGLE *Google Play", "24000.00"), ("2027-01-05", "PINEAPPLE CO", "24000.00"), ("2027-01-06", "NOTEBOOK SHOP", "24000.00")) == []
    now = after.state(store, store.sub(i))
    assert now["kind"] == "clean" and now["text"] == "No ₦24,000.00 charge from Apple in your statement up to 2027-01-06"


def test_another_receipt_for_the_same_amount_is_only_a_hint(store):
    """The same price two days apart doesn't make it the same payment."""
    i = cancelled(store)
    store.run("INSERT INTO charges(date,company_key,company,raw,cents,currency,fingerprint,source,period) VALUES('2027-01-01','otherapp','Otherapp','Receipt in Gmail',2400000,'NGN','x','gmail',365)")
    found = statement(store, ("2027-01-03", "APPLE.COM/BILL", "24000.00"))
    assert "maybe_late" in [f["kind"] for f in found] and kind(store, i) == "ask"
    c = after.question(store, store.sub(i))
    assert after.hint(store, c) == "You also have a receipt from Otherapp for the same amount on 2027-01-01, so it may be that one."


def test_an_unknown_price_is_never_called_clean(store):
    i = cancelled(store, cents=0)
    statement(store, ("2027-01-03", "APPLE.COM/BILL", "24000.00"))
    assert kind(store, i) == "blind"


def test_the_same_company_in_another_currency_is_asked_about(store):
    i = cancelled(store, biller="")
    statement(store, ("2027-01-03", "NOTELY", "15.00"), currency="USD")
    assert kind(store, i) == "ask"
    after.answer(store, store.sub(i), after.question(store, store.sub(i)), True)
    assert [f["kind"] for f in after.scan(store)] == ["after_cancel"]


def test_without_a_known_store_only_the_exact_price_is_asked_about(store):
    i = cancelled(store, biller="")
    assert statement(store, ("2027-01-03", "APPLE.COM/BILL", "24100.00")) == [] and kind(store, i) == "clean"
    assert [f["kind"] for f in statement(store, ("2027-01-04", "APPLE.COM/BILL", "24000.00"))] == ["maybe_late"]


def text_of(*rows, before=""):
    return (before + "Date,Description,Amount\n" + "".join(f"{r}\n" for r in rows)).encode()


def read(store, data, name="s.csv", ai=None):
    reader.save(store, reader.read_statement(name, data, "NGN", "DMY", ai))
    return after.scan(store)


@pytest.mark.parametrize("first", ["2026-12-25", "2026-12-28", "2027-01-05", "2027-03-01"])
def test_a_statement_that_may_have_begun_too_late_is_not_a_check(store, first):
    """Due on 24 December. The first payment in the file says nothing about the days before it."""
    i = cancelled(store)
    read(store, text_of(f"{first},CAFE,-3.00", "2027-03-20,SHOP,-5.00"))
    now = after.state(store, store.sub(i))
    assert now["kind"] == "unknown" and "may not cover 2026-12-24" in now["text"]


@pytest.mark.parametrize("before", ["Statement period,01/12/2026 to 31/12/2026\n", "Account,123\nStart date,1 December 2026\nEnd date,31 December 2026\n", "Transactions from 2026-12-01 to 2026-12-31\n"])
def test_the_dates_a_statement_prints_are_enough(store, before):
    i = cancelled(store)
    store.clock = lambda: __import__("datetime").datetime(2027, 1, 9, tzinfo=__import__("datetime").timezone.utc)
    read(store, text_of("2026-12-26,CAFE,-3.00", before=before))
    now = after.state(store, store.sub(i))
    assert now["kind"] == "clean" and now["until"] == "2026-12-31"


@pytest.mark.parametrize("before", [
    "Offer valid from 01/12/2026 to 31/12/2026\n",                            # not about the statement
    "Statement period,01/12/2026 to 28/12/2026\n",                            # a payment outside it, so it can't be right
    "Statement period,31/12/2026 to 01/12/2026\n"])
def test_dates_that_cannot_be_the_period_are_ignored(store, before):
    i = cancelled(store)
    read(store, text_of("2026-12-26,CAFE,-3.00", "2026-12-30,CAFE,-3.00", before=before))
    assert kind(store, i) == "unknown"


def test_a_period_that_is_not_over_covers_only_the_days_so_far(store):
    i = cancelled(store)
    store.clock = lambda: __import__("datetime").datetime(2026, 12, 26, tzinfo=__import__("datetime").timezone.utc)
    read(store, text_of("2026-12-20,CAFE,-3.00", before="Statement period,01/12/2026 to 31/12/2026\n"))
    assert kind(store, i) == "unknown"


def test_two_statements_with_a_hole_between_them_are_not_a_check(store):
    i = cancelled(store)
    read(store, text_of("2026-12-20,CAFE,-3.00", "2026-12-24,CAFE,-3.00"))
    read(store, text_of("2026-12-27,CAFE,-3.00", "2027-01-20,CAFE,-3.00"))
    assert kind(store, i) == "unknown"
    read(store, text_of("2026-12-25,CAFE,-4.00", "2026-12-26,CAFE,-4.00"))     # now it is filled
    assert kind(store, i) == "clean"


def test_money_coming_in_also_shows_the_day_was_there(store):
    i = cancelled(store)
    read(store, text_of("2026-12-20,WAGES,+500.00", "2026-12-26,CAFE,-3.00", "2026-12-30,WAGES,+500.00"))
    assert kind(store, i) == "clean"


def test_lines_that_could_not_be_read_are_never_an_all_clear(store):
    i = cancelled(store)
    read(store, text_of("2026-12-20,CAFE,-3.00", "2026-12-24,SOMETHING,2x4000y0", "2027-01-10,SHOP,-5.00"))
    now = after.state(store, store.sub(i))
    assert now["kind"] == "part" and "couldn't be read for certain" in now["text"]
    read(store, text_of("2026-12-20,CAFE,-3.00", "2027-01-10,SHOP,-5.00"))     # a good copy settles it
    assert kind(store, i) == "clean"


def test_opening_balances_and_totals_are_not_unread_lines(store):
    i = cancelled(store)
    read(store, text_of("2026-12-20,Opening balance,", "2026-12-20,CAFE,-3.00", "2027-01-10,SHOP,-5.00", "Total,,-8.00"))
    assert kind(store, i) == "clean"


def test_dates_that_can_be_read_two_ways_are_never_an_all_clear(store):
    i = cancelled(store, next_bill="2027-01-04", at="2027-01-05")
    read(store, text_of("03/01/2027,CAFE,-3.00", "09/01/2027,SHOP,-5.00"))
    assert kind(store, i) == "part"


def test_a_pdf_that_ai_had_to_read_is_never_an_all_clear(store):
    from test_statements import make_pdf

    class AI:
        def extract_charges(self, text):
            return [{"date": "2026-12-20", "description": "CAFE", "amount": "3.00", "currency": "NGN", "source_line": "Dec 20 2026 | CAFE | 3.00"},
                    {"date": "2027-01-10", "description": "SHOP", "amount": "5.00", "currency": "NGN", "source_line": "Jan 10 2027 | SHOP | 5.00"}]
    i = cancelled(store)
    read(store, make_pdf(["A strange statement layout nobody has seen", "Dec 20 2026 | CAFE | 3.00", "On the 24th of December: APPLE took 24,000.00", "Jan 10 2027 | SHOP | 5.00"]), "s.pdf", AI())
    assert kind(store, i) == "part"                       # it left the Apple line out, and nobody would have known


def test_a_pdf_line_that_breaks_in_two_is_noticed(store):
    from test_statements import make_pdf
    i = cancelled(store)
    good = ["20/12/2026 CAFE -3.00", "26/12/2026 CAFE -3.00", "10/01/2027 SHOP -5.00"]
    read(store, make_pdf(["My Bank, statement of account for you", *good[:1], "24/12/2026 APPLE.COM/BILL", "CORK IE -24,000.00", *good[1:]]), "s.pdf")
    assert kind(store, i) == "part"
    read(store, make_pdf(["My Bank, statement of account for you", "Statement period: 01/12/2026 - 31/01/2027", *good]), "s.pdf")
    assert kind(store, i) == "clean"


def test_the_reminder_stays_until_the_day_is_really_checked(ready):
    i = cancelled(ready.store, currency="USD", cents=2400)
    ready.store.run("INSERT INTO reminders(sub_id,kind,due,text) VALUES(?,'statement','2027-01-02','Time to check')", i)
    left = lambda: ready.store.one("SELECT count(*) n FROM reminders WHERE sub_id=? AND done=0", i)["n"]
    ready.upload("a.csv", text_of("2027-01-05,CAFE,-3.00", "2027-01-20,SHOP,-5.00"))
    assert left() == 1
    ready.upload("b.csv", text_of("2026-12-20,CAFE,-3.00", "2027-01-20,SHOP,-5.00"))
    assert left() == 0


def test_a_clean_check_is_written_down_once(store):
    i = cancelled(store)
    statement(store, ("2027-01-10", "SHOP", "5.00"))
    after.scan(store)
    assert store.one("SELECT count(*) n FROM activity WHERE action='checked after cancelling' AND sub_id=?", i)["n"] == 1


def test_telegram_asks_and_takes_the_answer(ready):
    i = cancelled(ready.store)
    ready.upload("j.csv", b"Date,Description,Amount\n2026-12-20,CAFE,-3.00\n2027-01-03,APPLE.COM/BILL,-24000.00\n".replace(b"Amount\n", b"Amount\n"))
    c = ready.store.one("SELECT * FROM charges WHERE raw='APPLE.COM/BILL'")
    ready.store.run("UPDATE charges SET currency='NGN' WHERE id=?", c["id"])
    ready.app.bot._maybe(ready.store.sub(i), ready.store.one("SELECT * FROM charges WHERE id=?", c["id"]))
    assert "Is this Notely?" in ready.last() and "reportaproblem.apple.com" in ready.last()
    ready.press("Yes, that's them")
    assert "Prepare a dispute" in str(ready.screen.sent[-1])
    ready.app.bot._button({"id": "1", "data": f"theirs:{i}:{c['id']}:no"}, {"message_id": 1})
    assert "already answered" in ready.last()


def test_not_sure_says_when_it_asks_again(ready):
    ready.press("Not sure")
    assert "again on 2027-01-03" in ready.last()


def test_the_website_asks_shows_and_labels_it(tmp_path, clock, google):  # noqa: F811
    house = build(tmp_path, clock, google)
    b, app = asked(house, clock)
    store, i = app.store, cancelled(app.store)
    page = b.get(f"/sub/{i}").text
    assert "Send a statement from after 27 December" in page and "Checked: no new charge" not in page
    statement(store, ("2027-01-03", "APPLE.COM/BILL", "24000.00"))
    assert "Is this charge from them?" in b.get("/home").text
    page = b.get(f"/sub/{i}").text
    assert "Is this charge from Notely?" in page and "3 January 2027" in page and "is cancelled" not in page
    c = after.question(store, store.sub(i))
    b.post(f"/sub/{i}/theirs", charge="999", answer="yes")                    # only a charge that was asked about
    assert "Is this charge from Notely?" in b.get(f"/sub/{i}").text
    page = b.post(f"/sub/{i}/theirs", charge=c["id"], answer="no").text
    assert "Checked: no new charge" in page and "Confirmed by you" in page and ">Proven<" not in page
    assert "No new charge up to 3 January" in b.get("/home").text
    statement(store, ("2027-01-15", "APPLE.COM/BILL", "24000.00"), first="2027-01-04")
    b.get(f"/sub/{i}")
    page = b.post(f"/sub/{i}/theirs", charge=after.question(store, store.sub(i))["id"], answer="yes").text
    assert "Yes, prepare the letter" in page and "Checked: no new charge" not in page
