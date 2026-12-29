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


def test_a_store_line_with_another_companys_receipt_is_explained(store):
    i = cancelled(store)
    store.run("INSERT INTO charges(date,company_key,company,raw,cents,currency,fingerprint,source,period) VALUES('2027-01-02','otherapp','Otherapp','Receipt in Gmail',2400000,'NGN','x','gmail',365)")
    statement(store, ("2027-01-03", "APPLE.COM/BILL", "24000.00"))
    assert kind(store, i) == "clean"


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


def test_a_statement_that_skips_the_day_is_not_a_check(store):
    i = cancelled(store)
    statement(store, ("2027-03-20", "SHOP", "5.00"), first="2027-03-01")
    now = after.state(store, store.sub(i))
    assert now["kind"] == "unknown" and "doesn't show 2026-12-24" in now["text"]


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
