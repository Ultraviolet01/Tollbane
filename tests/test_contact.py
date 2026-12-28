"""Finding how to cancel: AI may suggest, plain code checks, the owner decides."""
import sqlite3

from tollbane import ais
from tollbane.ai import AIError, checked_contact, open_more
from tollbane.db import Store

PAGE = "https://www.streambox.com/help"


def blocks(text, url=PAGE, results=()):
    return [{"type": "web_search_tool_result", "content": [{"url": u} for u in results]},
            {"type": "web_fetch_tool_result", "content": {"type": "web_fetch_result", "url": url, "content": {
                "type": "document", "source": {"type": "text", "data": text}}}}]


def answer(**found):
    return {"email": "", "phone": "", "cancel_page": "", **found}


def test_keeps_what_the_companys_page_shows():
    text = "Members: Help@streambox.com or call (555) 555-0100."
    assert checked_contact("Streambox", answer(email="help@streambox.com", phone="+1 555 555 0100"), blocks(text)) == {
        "email": "help@streambox.com", "phone": "+15555550100", "page": PAGE}


def test_drops_anything_it_cannot_see_there():
    text = "Write to help@streambox.com or call 555 555 0100"
    for found in (answer(email="cancel@streambox.com"), answer(email="elp@streambox.com"), answer(phone="+15555550199"), answer(phone="555 555 0100")):
        assert checked_contact("Streambox", found, blocks(text)) == {}
    bad = "Write to help@evil.com"
    assert checked_contact("Streambox", answer(email="help@evil.com"), blocks(bad)) == {}
    for url in ("https://howtocancel.com/x", "http://streambox.com/x", "https://howtocancel.com/streambox", "https://streambox.evil.com/x", "https://streambox-cancellation.com/x"):
        assert checked_contact("Streambox", answer(email="help@streambox.com"), blocks(text, url)) == {}
    failed = [{"type": "web_fetch_tool_result", "content": {"type": "web_fetch_tool_result_error", "error_code": "unavailable"}},
              {"type": "web_search_tool_result", "content": {"type": "web_search_tool_result_error", "error_code": "unavailable"}}]
    assert checked_contact("Streambox", answer(email="help@streambox.com"), failed) == {}


def test_cancel_page_must_be_real_and_theirs():
    mine, other = "https://streambox.com/cancel", "https://howtocancel.com/streambox"
    assert checked_contact("Streambox", answer(cancel_page=mine), blocks("", results=[mine])) == {"cancel_page": mine}
    assert checked_contact("Streambox", answer(cancel_page=mine), blocks("")) == {}
    assert checked_contact("Streambox", answer(cancel_page=other), blocks("", results=[other])) == {}
    assert checked_contact("Streambox", answer(cancel_page=mine + "?lang=en"), blocks("", results=[mine])) == {"cancel_page": mine}
    assert checked_contact("Streambox", answer(cancel_page=mine), blocks(f"Go to {mine} now")) == {"cancel_page": mine}
    assert checked_contact("Streambox", answer(), blocks("You can cancel your plan in settings.")) == {"cancel_page": PAGE}
    assert checked_contact("Streambox", answer(), blocks("You can cancel your plan in settings.", other)) == {}


def test_what_strangers_write_on_a_forum_is_not_the_companys_word():
    text = "You can cancel your plan. Call their support on (555) 555-0100 or write to help@streambox.com"
    for url in ("https://station.streambox.com/questions/please-cancel-my-subscription-fa19", "https://community.streambox.com/how-to-cancel", "https://streambox.com/forum/cancel", "https://discuss.streambox.com/t/cancel/12"):
        found = answer(email="help@streambox.com", phone="+15555550100", cancel_page=url)
        assert checked_contact("Streambox", found, blocks(text, url, results=[url])) == {}
        assert checked_contact("Streambox", found, blocks(f"Ask others: {url}")) == {}
    for url in ("https://streambox.com/cancel", "https://help.streambox.com/articles/cancel-my-plan", "https://support.streambox.com/answer/123"):
        assert checked_contact("Streambox", answer(cancel_page=url), blocks("", results=[url])) == {"cancel_page": url}


class Finder:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def find_contact(self, company):
        self.asked.append(company)
        out = self.answers.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def find(p, *answers):
    p.app.bot.services.ai = Finder(*answers)
    p.press("Cancel it", "Fitgym")
    return p.app.bot.services.ai


def labels(p):
    return " ".join(x["text"] for x in p.screen.sent[-1]["buttons"])


def test_shows_what_it_found_and_waits_for_a_yes(ready):
    ai = find(ready, {"email": "help@fitgym.com", "page": "https://fitgym.com/help"})
    assert "help@fitgym.com" in ready.last() and "https://fitgym.com/help" in ready.last() and "right company" in ready.last()
    assert "Email" in labels(ready) and "Phone" not in labels(ready)
    assert not ready.store.all("SELECT * FROM approvals") and not ready.store.all("SELECT * FROM jobs")
    ready.press("Email")
    assert "Your yes is needed" in ready.last() and "help@fitgym.com" in ready.last()
    assert not ready.store.all("SELECT * FROM jobs")
    ready.press("Cancel it", "Fitgym")
    assert ai.asked == ["Fitgym"]                         # it remembers


def test_owner_can_correct_it(ready):
    find(ready, {"phone": "+15555550111", "page": "https://fitgym.com/help"})
    ready.press("different contact")
    ready.type("nonsense")
    ready.type("real@fitgym.com")
    assert "Your yes is needed" in ready.last() and "real@fitgym.com" in ready.last()


def test_asks_when_nothing_is_found_or_search_fails(ready):
    for out in ({}, AIError("down")):
        find(ready, out)
        assert "won't guess" in ready.last() and "Email" in labels(ready) and "Phone" in labels(ready)


def test_only_a_cancel_page(ready):
    url = "https://fitgym.com/cancel"
    find(ready, {"cancel_page": url})
    assert url in ready.last() and "Email" not in labels(ready)
    ready.press("Website")
    assert url in ready.last()


def test_older_database_gets_the_new_column(tmp_path):
    old = sqlite3.connect(tmp_path / "t.db")
    old.execute("CREATE TABLE companies(company_key TEXT PRIMARY KEY, email TEXT, phone TEXT, url TEXT, added_by TEXT)")
    old.execute("INSERT INTO companies VALUES('x','a@x.com',NULL,NULL,'owner')")
    old.commit()
    old.close()
    row = Store(tmp_path / "t.db").one("SELECT * FROM companies")
    assert row["email"] == "a@x.com" and row["cancel_url"] is None


def test_pages_it_only_listed_are_opened_and_checked(monkeypatch):
    listed = ["https://community.streambox.com/cancel", "https://howtocancel.com/streambox", "https://streambox.com/news", "https://docs.streambox.com/support"]
    pages, asked = {"https://docs.streambox.com/support": "Write to help@streambox.com"}, []
    monkeypatch.setattr(ais, "read_page", lambda url, names: asked.append(url) or ((url, pages[url]) if url in pages else None))
    found, seen = answer(email="help@streambox.com", phone="+15555550199", cancel_page="https://streambox.com/billing"), [{"type": "web_search_tool_result", "content": [{"url": u} for u in listed]}]
    got = checked_contact("Streambox", found, seen + open_more("Streambox", found, seen))
    assert got == {"email": "help@streambox.com", "page": "https://docs.streambox.com/support"}        # the number and the billing page were not there
    assert sorted(asked) == ["https://docs.streambox.com/support", "https://streambox.com/billing", "https://streambox.com/news"]
    asked.clear()
    assert open_more("Streambox", answer(), blocks("", "https://streambox.com/help")) == [] and not asked
