"""Mistakes nobody planned for: a job never hangs, is never sent twice, and the person hears about it once."""
import threading
import urllib.request

import pytest

from test_alerts import approve, asked
from test_flow import cancel, sub
from test_gmail import build, google  # noqa: F401
from tollbane.app import server


class Odd:
    """A service whose answer has a hole in it."""
    def __init__(self, err=KeyError("id")):
        self.err, self.sent = err, 0

    def send(self, *_, **__):
        self.sent += 1
        raise self.err

    def inbound(self):
        return []


def job(p):
    return p.store.one("SELECT * FROM jobs ORDER BY id DESC")


@pytest.mark.parametrize("err", [KeyError("id"), TypeError("x"), ValueError("x"), AttributeError("x"), RuntimeError("x")])
def test_an_odd_answer_while_sending_is_unknown_and_never_repeated(ready, err):
    mail = ready.worker.services.mail = Odd(err)
    cancel(ready)
    ready.press("Approve")
    for _ in range(4):
        ready.later(seconds=20)
    assert job(ready)["status"] == "unknown" and not ready.worker.busy() and mail.sent == 1
    assert sub(ready)["status"] == "not_proven"
    assert ready.said().count("may or may not have gone out") == 1 and "Something went wrong on my side" not in ready.said()
    assert ready.store.one("SELECT 1 FROM activity WHERE action='worker crashed'")


def test_a_mistake_before_anything_left_says_nothing_was_sent(ready, monkeypatch):
    from tollbane import lock
    mail = ready.worker.services.mail = Odd()
    cancel(ready)
    ready.press("Approve")
    monkeypatch.setattr(lock, "spend", lambda *_: 1 / 0)
    for _ in range(3):
        ready.later(seconds=20)
    assert job(ready)["status"] == "failed" and mail.sent == 0 and not ready.worker.busy()
    assert ready.said().count("Nothing was cancelled") == 1


def test_a_mistake_after_it_left_keeps_watching_for_the_reply(ready, monkeypatch):
    from tollbane import asks
    from test_flow import Mail
    mail = ready.worker.services.mail = Mail()
    cancel(ready)
    ready.press("Approve")
    monkeypatch.setattr(asks, "close", lambda *_: 1 / 0)
    ready.later(seconds=20)
    assert job(ready)["status"] == "waiting" and sub(ready)["status"] == "waiting" and sub(ready)["requested_at"]
    monkeypatch.undo()
    mail.box.append(("a@practice-company.example", "Your membership has been cancelled."))
    ready.later(seconds=5)
    assert sub(ready)["status"] == "cancelled"


def test_one_bad_job_does_not_stop_the_others_or_the_reminders(ready):
    ready.worker.services.mail = Odd()
    ready.store.run("INSERT INTO reminders(sub_id,kind,due,text) VALUES(1,'statement','2026-12-27','Look at your statement')")
    cancel(ready)
    ready.press("Approve")
    ready.later(seconds=20)
    assert "Look at your statement" in ready.said()


def test_a_call_that_can_never_be_checked_ends(ready):
    class Phone:
        def start(self, *_): return "c1"
        def status(self, *_): return {}["ended"]
        def stop(self, *_): pass
    ready.worker.services.phone = Phone()
    cancel(ready, route="Phone")
    ready.press("Approve")
    for _ in range(5):
        ready.later(seconds=30)
    assert job(ready)["status"] == "calling"
    assert ready.store.one("SELECT count(*) n FROM activity WHERE action='worker crashed'")["n"] == 1       # said once, not every few seconds
    ready.later(hours=1)
    assert job(ready)["status"] == "unknown" and not ready.worker.busy() and sub(ready)["status"] == "not_proven"


def test_a_broken_inbox_does_not_stop_reminders_or_repeat_itself(ready):
    from test_flow import Mail
    mail = ready.worker.services.mail = Mail()
    cancel(ready)
    ready.press("Approve")
    ready.later(seconds=20)
    mail.inbound = lambda: {}["messages"]
    ready.store.run("INSERT INTO reminders(sub_id,kind,due,text) VALUES(1,'statement','2026-12-27','Look at your statement')")
    before = len(ready.screen.sent)
    for _ in range(4):
        ready.later(seconds=5)
    assert "Look at your statement" in ready.said() and len(ready.screen.sent) == before + 1


def test_a_stranger_opening_wake_again_and_again_starts_nothing(tmp_path, clock, google, monkeypatch):  # noqa: F811
    house = build(tmp_path, clock, google)
    asked(house, clock)
    turns, now = [], [1000.0]
    monkeypatch.setattr(house, "tick", lambda: turns.append(1))
    monkeypatch.setattr("tollbane.app.time.time", lambda: now[0])
    monkeypatch.setattr("tollbane.app.time.sleep", lambda s: now.__setitem__(0, now[0] + s))
    s = server(house, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def wake():
        with urllib.request.urlopen(f"http://127.0.0.1:{s.server_port}/wake") as r:
            assert r.status == 200
    try:
        for _ in range(20):
            wake()
        assert len(turns) == 1
        now[0] += 300                                     # the timer, five minutes later
        wake()
        assert len(turns) == 2
        now[0] -= 5000                                    # the clock was put right
        wake()
        assert len(turns) == 3
    finally:
        s.shutdown()
