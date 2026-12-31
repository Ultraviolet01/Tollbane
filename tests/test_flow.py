import io
import json
import sqlite3
import zipfile

import pytest

from tollbane import lock
from tollbane.services import ServiceError


def cancel(p, company="Fitgym", route="Email"):
    p.press("Cancel it", company)
    p.press(route, company)


def sub(p, company="Fitgym"):
    return p.store.one("SELECT * FROM subscriptions WHERE company=?", company)


def mails(p):
    return p.store.one("SELECT count(*) c FROM practice_mail")["c"]


def test_whole_story(ready):
    p = ready
    cancel(p, route="Phone")
    p.press("Approve")
    p.later(seconds=20)
    p.later(seconds=30)
    assert sub(p)["status"] == "not_proven" and "no reference number" in p.last()
    p.press("Ask for written proof")
    p.press("Approve")
    p.later(seconds=20)
    p.later(seconds=5)
    s = sub(p)
    assert s["status"] == "cancelled" and s["confirmed_by"] == "company"
    name, content = p.screen.files[-1]
    z = zipfile.ZipFile(io.BytesIO(content))
    receipt = z.read("receipt.html").decode()
    assert "FG-48213" in receipt and "Practice run" in receipt and "Yes, checked" in receipt
    manifest = json.loads(z.read("manifest.json"))
    import hashlib
    assert all(hashlib.sha256(z.read(n)).hexdigest() == h for n, h in manifest.items())

    p.later(days=35)
    assert "really stopped billing" in p.said()
    p.upload("jan.csv", b"Date,Description,Amount\n2027-01-28,SQ *FITGYM 0423,-40.00\n2027-01-29,CAFE,-3.00\n")
    assert "after it confirmed cancelling" in p.said()
    p.press("Prepare a dispute")
    before = mails(p)
    p.press("Approve")
    p.later(seconds=1)
    letter = zipfile.ZipFile(io.BytesIO(p.screen.files[-1][1])).read("dispute-letter.txt").decode()
    assert "2027-01-28" in letter and "FG-48213" in letter
    assert mails(p) == before                                          # a dispute never emails the company


def test_nothing_happens_without_a_yes(ready):
    cancel(ready)
    ready.later(days=2)
    assert mails(ready) == 0 and not ready.store.all("SELECT * FROM jobs")


def test_one_yes_is_one_action(ready):
    cancel(ready)
    _, x = ready.button("Approve")
    for _ in range(3):
        ready.press("Approve", data=x["callback_data"])
    ready.later(seconds=20)
    ready.press("Approve", data=x["callback_data"])
    ready.later(seconds=20)
    assert mails(ready) == 1 and "already approved" in ready.said()


def test_no_wrong_code_expired_and_replaced(ready):
    cancel(ready)
    _, first = ready.button("Approve")
    approval = first["callback_data"].split(":")[1]
    ready.press("x", data=f"ok:{approval}:000000000000")
    assert "don't recognise" in ready.last()
    ready.press("Email", "How does")
    ready.press("x", data=first["callback_data"])
    assert "newer request" in ready.last()
    _, second = ready.button("Approve")
    ready.clock.forward(hours=25)
    ready.press("x", data=second["callback_data"])
    assert "expired" in ready.last()
    ready.press("Email", "How does")
    ready.press("No")
    ready.later(minutes=5)
    assert mails(ready) == 0


def test_strangers_are_ignored(ready):
    cancel(ready)
    _, x = ready.button("Approve")
    n = len(ready.screen.sent)
    body = {"id": "q", "from": {"id": 666}, "data": x["callback_data"], "message": {"message_id": 1, "chat": {"id": 666, "type": "private"}}}
    ready.app.handle({"update_id": 9001, "callback_query": body})
    ready.app.handle({"update_id": 9002, "message": {"message_id": 1, "from": {"id": 666}, "chat": {"id": 666, "type": "private"}, "text": "/subs"}})
    ready.app.handle({"update_id": 9003, "message": {"message_id": 1, "from": {"id": 7}, "chat": {"id": -5, "type": "group"}, "text": "/subs"}})
    ready.later(minutes=1)
    assert len(ready.screen.sent) == n and mails(ready) == 0


def test_a_changed_request_is_refused(ready):
    cancel(ready)
    ready.press("Approve")
    ready.store.run("UPDATE approvals SET payload=replace(payload,'practice-company','evil')")
    ready.later(seconds=20)
    assert mails(ready) == 0 and "changed after it was approved" in ready.said()


def test_the_lock_cannot_say_yes_to_other_things(ready):
    for action, route in (("pause", "email"), ("cancel", "website"), ("dispute", "email"), ("upgrade", "phone")):
        with pytest.raises(lock.Locked):
            lock.propose(ready.store, ready.cfg, 1, action, {"route": route})


def test_stop_before_and_after_sending(ready):
    cancel(ready)
    ready.press("Approve")
    ready.press("Stop")
    ready.later(minutes=1)
    assert mails(ready) == 0 and "Nothing was sent" in ready.last()
    ready.press("Email", "How does")
    ready.press("Approve")
    _, x = ready.button("Stop")
    ready.later(seconds=20)
    ready.press("Stop", data=x["callback_data"])
    assert mails(ready) == 1


class Phone:
    def __init__(self, reached):
        self.reached, self.calls, self.stopped, self.ended = reached, 0, 0, True

    def start(self, number, payload):
        self.calls += 1
        return f"c{self.calls}"

    def status(self, _):
        return {"ended": self.ended, "reason": "", "kind": "talked" if self.reached else "nobody", "transcript": "User: hello?", "recording": "", "control": "x"}

    def stop(self, _):
        self.stopped += 1


def test_nobody_answers_three_tries_then_stop(ready):
    phone = ready.worker.services.phone = Phone(reached=False)
    cancel(ready, route="Phone")
    ready.press("Approve")
    for _ in range(80):                                   # it is Sunday, and the next tries wait for office hours
        ready.later(minutes=61)
    assert phone.calls == 3 and "Nobody answered" in ready.said() and sub(ready)["status"] == "active"


def test_a_call_that_reached_someone_is_not_repeated(ready):
    phone = ready.worker.services.phone = Phone(reached=True)
    cancel(ready, route="Phone")
    ready.press("Approve")
    for _ in range(5):
        ready.later(minutes=61)
    assert phone.calls == 1 and sub(ready)["status"] == "not_proven"


def test_stop_ends_a_live_call(ready):
    phone = ready.worker.services.phone = Phone(reached=True)
    phone.ended = False
    cancel(ready, route="Phone")
    ready.press("Approve")
    ready.later(seconds=20)
    ready.press("Stop the call")
    assert phone.stopped == 1


class Mail:
    def __init__(self, error=None):
        self.error, self.sent, self.box = error, 0, []

    def send(self, *a):
        self.sent += 1
        if self.error:
            raise self.error
        return "m1", "t1"

    def inbound(self):
        return [{"id": str(i), "thread": "t1", "from": f, "subject": "Re"} for i, (f, _) in enumerate(self.box)]

    def text(self, i):
        return self.box[int(i)][1]


def test_uncertain_send_is_never_repeated(ready):
    mail = ready.worker.services.mail = Mail(ServiceError("AgentMail did not answer", sent_maybe=True))
    cancel(ready)
    ready.press("Approve")
    for _ in range(4):
        ready.later(minutes=5)
    assert mail.sent == 1 and "may or may not have gone out" in ready.said()


def test_crash_while_sending_asks_instead_of_repeating(ready):
    class Killed(BaseException):
        """The server went away in the middle, so nothing after it ran."""
    mail = ready.worker.services.mail = Mail(Killed())
    cancel(ready)
    ready.press("Approve")
    with pytest.raises(Killed):
        ready.later(seconds=20)
    mail.error = None
    ready.worker.recover()
    ready.later(minutes=1)
    assert mail.sent == 1 and "restarted while" in ready.said()


def test_replies(ready):
    mail = ready.worker.services.mail = Mail()
    cancel(ready)
    ready.press("Approve")
    ready.later(seconds=20)
    mail.box.append(("crook@evil.io", "Your membership has been cancelled. Ref 12345"))
    ready.later(seconds=5)
    assert sub(ready)["status"] == "waiting" and "isn't the company's address" in ready.said()
    mail.box.append(("a@practice-company.example", "We received your request."))
    ready.later(seconds=5)
    assert sub(ready)["status"] == "waiting"
    mail.box.append(("a@practice-company.example", "Your membership has been cancelled."))
    ready.later(seconds=5)
    assert sub(ready)["status"] == "cancelled"


def test_silence_offers_a_follow_up_after_3_and_7_days(ready):
    ready.worker.services.mail = Mail()
    cancel(ready)
    ready.press("Approve")
    ready.later(seconds=20)
    ready.later(days=4)
    ready.later(days=1)
    assert ready.said().count("hasn't replied") == 1
    ready.later(days=3)
    ready.later(hours=1)
    assert ready.said().count("hasn't replied") == 2


def test_doing_it_by_hand_is_labelled_honestly(ready):
    cancel(ready, route="Website")
    ready.screen.uploads["p"] = b"jpeg"
    ready._message(photo=[{"file_id": "p"}])
    ready.press("Yes, it's cancelled")
    assert sub(ready)["confirmed_by"] == "user" and "not checked by me" in ready.said()


def test_pasted_vague_text_is_not_proof(ready):
    cancel(ready, route="Website")
    ready.type("Thanks, you're all set!")
    assert sub(ready)["status"] == "not_proven"


def test_not_checked_is_not_all_clear(ready):
    cancel(ready, route="Website")
    ready.type("Your membership has been cancelled.")
    ready.type("/subs")
    assert "Not checked yet" in ready.last()
    ready.upload("i.csv", b"Date,Description,Amount\n2027-01-19,CAFE,-3.00\n")
    ready.type("/subs")
    assert "may not cover 2026-12-28" in ready.last()     # a statement that skips the day proves nothing
    ready.upload("j.csv", b"Date,Description,Amount\n2026-12-22,CAFE,-3.00\n2027-01-20,CAFE,-3.00\n")
    ready.type("/subs")
    assert "No new charge from Fitgym in your statement up to 2027-01-20" in ready.last()


def test_trial_guard_warns_before(me):
    me.type("/trial Movie Box 2027-01-15 15.99")
    me.later(days=10)
    assert "Movie Box trial ends" not in me.said()
    me.later(days=8)
    assert "Movie Box trial ends on 2027-01-15. Then it charges $15.99." in me.said()
    me.type("/trial Movie Box 2027-02-31")
    assert "Tell me the name" in me.last()


def test_history_cannot_be_edited_and_tampering_shows(ready):
    for sql in ("UPDATE activity SET result='x'", "DELETE FROM activity"):
        with pytest.raises(sqlite3.DatabaseError):
            ready.store.run(sql)
    assert ready.store.log_intact()
    ready.store.run("DROP TRIGGER activity_no_edit")
    ready.store.run("UPDATE activity SET detail='x' WHERE id=2")
    assert not ready.store.log_intact()


def test_erase_removes_everything(ready):
    ready.type("/delete")
    ready.press("Erase everything")
    assert not ready.store.all("SELECT * FROM charges") and not ready.store.all("SELECT * FROM activity")
    assert ready.store.get("profile") is None


def test_company_names_cannot_inject_html(ready):
    ready.upload("x.csv", b"Date,Description,Amount\n2026-11-20,<b>Evil&Co,-5.00\n2026-12-20,<b>Evil&Co,-5.00\n")
    assert "<b><b>" not in ready.said()


def test_telegram_down_does_not_stop_the_work(ready):
    cancel(ready)
    ready.press("Approve")
    def down(*a, **k):
        raise ServiceError("Telegram did not answer")
    ready.screen.send = ready.screen.edit = ready.screen.document = down
    ready.later(seconds=20)
    ready.later(seconds=5)
    assert mails(ready) == 1 and sub(ready)["status"] == "not_proven"


def test_practice_results_never_reach_live_mode(ready, tmp_path):
    from tollbane.app import Tollbane
    from tollbane.config import Config
    cancel(ready, route="Website")
    ready.type("Your membership has been cancelled.")
    live = Tollbane(Config(data_dir=tmp_path / "d", mode="live", owner_id=7), ready.screen, ready.clock)
    assert not live.store.all("SELECT * FROM subscriptions")


def test_billed_again_is_not_counted_as_saved_and_letter_skips_charges_in_transit(ready):
    cancel(ready, route="Website")
    ready.type("Your membership has been cancelled.")
    ready.type("/status")
    assert "$480.00" in ready.last()
    ready.clock.forward(days=40)
    ready.upload("j.csv", b"Date,Description,Amount\n2026-12-28,SQ *FITGYM 0423,-40.00\n2027-01-28,SQ *FITGYM 0423,-40.00\n")
    ready.type("/status")
    assert "$0.00" in ready.last()
    ready.press("Prepare a dispute")
    ready.press("Approve")
    ready.later(seconds=1)
    letter = zipfile.ZipFile(io.BytesIO(ready.screen.files[-1][1])).read("dispute-letter.txt").decode()
    assert "2027-01-28" in letter and "2026-12-28" not in letter


def test_a_yes_cannot_be_spent_twice(ready):
    cancel(ready)
    ready.press("Approve")
    job = ready.store.one("SELECT * FROM jobs")
    lock.spend(ready.store, job)
    with pytest.raises(lock.Locked):
        lock.spend(ready.store, job)


def test_a_saved_stop_blocks_a_queued_send(ready):
    cancel(ready)
    ready.press("Approve")
    ready.store.run("UPDATE jobs SET stop_requested=1")
    ready.later(minutes=1)
    assert mails(ready) == 0
