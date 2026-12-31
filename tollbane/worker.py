"""Carries out approved jobs. Saves before and after every outside action, so a crash can't cause a repeat."""
import hashlib
import json
import re
import sys
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import asks, checker, evidence, lock, phone, spots
from .db import iso
from .leaks import GRACE
from .services import ServiceError

LISTEN_DAYS = 60
SILENT = (3, 7, 14)    # days without an answer before the person is told. The first is cfg.nudge_days
FAST = 15             # minutes to stay awake for a quick answer
AFTER = (24, 72, 168)      # hours before the first, second and last reminder about something that is still open


def where(err):
    """The kind of mistake and the lines it came from. Not its message, which can quote somebody's email."""
    steps = [f"{Path(s.filename).name}:{s.lineno}" for s in traceback.extract_tb(err.__traceback__)]
    return f"{type(err).__name__} at {' > '.join(steps[-4:])}"


def _tag(job):
    """The code in our subject line. It is random, so one person's replies can never be taken for another's."""
    return json.loads(job["payload"]).get("tag", "")


class Worker:
    def __init__(self, store, cfg, services, ui):
        self.store, self.cfg, self.services, self.ui = store, cfg, services, ui
        self.down, self.own_mail = set(), set()
        self.look = None                                  # when to see what is still open
        self.saved = lambda: None                         # set by house.py: something worth keeping has changed
        self.lesson = lambda *_: None                     # set by house.py: (job, sub, how it ended, days, trick)

    def recover(self):
        """On start-up: anything caught mid-send may or may not have gone out, so ask instead of repeating."""
        for job in self.store.all("SELECT * FROM jobs WHERE status='sending'"):
            self._unknown(job, "Tollbane restarted while this was being sent")

    def tick(self):
        now = self.store.now()
        for job in self.store.all("SELECT * FROM jobs WHERE status='queued' AND run_after<=?", now):
            self._guard(self._start, job)
        for job in self.store.all("SELECT * FROM jobs WHERE status='calling'"):
            self._guard(self._follow_call, job)
        for name, step in (("inbox", self._read_mail), ("silence", self._nudge), ("what is open", self._remind), ("reminders", lambda: self._reminders(now))):
            try:
                step()
                self.down.discard(f"{name} crashed")
            except ServiceError:
                raise
            except Exception as err:                      # the other three still get their turn
                self._crash(name, err)

    def _reminders(self, now):
        for r in self.store.all("SELECT * FROM reminders WHERE done=0 AND due<=?", now[:10]):
            self.store.run("UPDATE reminders SET done=1 WHERE id=?", r["id"])
            if spots.outdated(self.store, r):
                continue
            self.ui.reminder(r)
            self.store.log("reminder sent", "ok", r["text"], r["sub_id"])

    def busy(self):
        soon = iso(self.store.clock() + timedelta(minutes=2))   # a retry in an hour is no reason to stay awake
        return bool(self.store.one("SELECT 1 FROM jobs WHERE status IN ('sending','calling') OR (status='queued' AND run_after<=?)", soon))

    def expecting(self):
        """An email left a moment ago. Many companies answer within minutes, so it's worth staying up for."""
        return bool(self.store.one("SELECT 1 FROM jobs WHERE status='waiting' AND route IN ('gmail','own','email') AND started_at>?", iso(self.store.clock() - timedelta(minutes=FAST))))

    def _guard(self, step, job):
        try:
            step(job)
            self.down.discard(job["id"])
        except ServiceError as e:
            if job["id"] not in self.down:                # say it once, not every few seconds
                self.store.log("service problem", "error", str(e), job["sub_id"], job["id"])
            self.down.add(job["id"])
        except Exception as err:
            self._crash(job["id"], err, job)
            self._settle_crash(job, self.store.job(job["id"]))
        now = self.store.job(job["id"])
        if now["status"] == "calling" and self._overdue(now):
            self._unknown(now, "The phone service never said how the call ended")

    def _crash(self, what, err, job=None):
        """A mistake nobody planned for. Written down once, not every few seconds."""
        key = f"{what} crashed"
        if key not in self.down:
            print(f"worker crashed: {where(err)}", file=sys.stderr)
            self.store.log("worker crashed", "error", type(err).__name__, *((job["sub_id"], job["id"]) if job else ()))
        self.down.add(key)

    def _settle_crash(self, before, job):
        """Leaves nothing half done. What may have gone out is never sent again."""
        starting, status = before["status"] == "queued", job["status"]
        if status == "sending" and job["route"] != "pack":
            self._unknown(job, "Something unexpected happened while this was being sent")
        elif starting and status in ("queued", "sending"):                    # nothing had left yet
            self._set(job, "failed", note="Something went wrong before anything was sent")
            self.ui.failed(job, "Something went wrong on my side before anything was sent.")
        elif starting and status in ("waiting", "calling"):                   # it left, so listen for the answer
            sub = self.store.sub(job["sub_id"])
            self._sub(sub["id"], status="waiting", route=job["route"], requested_at=sub["requested_at"] or self.store.now())
        elif status == "done" and self.store.sub(job["sub_id"])["status"] == "waiting":
            self._unknown(job, "Something went wrong while I was checking the call")

    def _overdue(self, job):
        begun = datetime.strptime(job["started_at"] or self.store.now(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return self.store.clock() - begun > timedelta(seconds=self.cfg.max_call_seconds + 1200)

    def _set(self, job, status, **more):
        fields = {"status": status, **more}
        if status in ("done", "failed", "stopped", "unknown"):
            fields["finished_at"] = self.store.now()
        self.store.run(f"UPDATE jobs SET {','.join(k + '=?' for k in fields)} WHERE id=?", *fields.values(), job["id"])

    def _sub(self, sub_id, **fields):
        self.store.run(f"UPDATE subscriptions SET {','.join(k + '=?' for k in fields)} WHERE id=?", *fields.values(), sub_id)
        self.saved()

    # starting -----------------------------------------------------------------

    def _start(self, job):
        with self.store.tx():
            # Claiming and checking Stop happen together, so Stop can't slip in between.
            if not self.store.run("UPDATE jobs SET status='sending', attempts=attempts+1, started_at=? "
                                  "WHERE id=? AND status='queued' AND stop_requested=0",
                                  self.store.now(), job["id"]).rowcount:
                return
            approval = self.store.one("SELECT * FROM approvals WHERE id=?", job["approval_id"])
            try:
                if job["attempts"] == 0:
                    action, payload = lock.spend(self.store, job)
                else:                                    # a retry of a call nobody answered
                    action, payload = approval["action"], json.loads(approval["payload"])
            except lock.Locked as e:
                self._set(job, "failed", note=str(e))
                self.store.log("blocked by approval lock", "stopped", str(e), job["sub_id"], job["id"])
                self.ui.failed(job, str(e))
                return
            self.store.log(f"{job['route']} starting", "ok", payload.get("to", ""), job["sub_id"], job["id"])
        if job["route"] == "pack":
            return self._dispute(job)
        if job["route"] == "own":                        # the owner has sent it themselves
            self._set(job, "waiting")
            asks.close(self.store, job["sub_id"])
            sub = self.store.sub(job["sub_id"])
            self._sub(sub["id"], status="waiting", route="own", requested_at=sub["requested_at"] or self.store.now())
            return self.ui.started(self.store.job(job["id"]))
        try:
            if job["route"] == "email":
                if not self.services.mail:
                    raise ServiceError("Email is not set up yet")
                message_id, thread = self.services.mail.send(payload["to"], payload["subject"], payload["body"], payload.get("cc", ""))
                self._set(job, "waiting", external_id=message_id, thread_id=thread)
                self.store.log("email sent", "ok", f"{payload['to']}: {payload['subject']}", job["sub_id"], job["id"])
            elif job["route"] == "gmail":
                if not self.services.gmail:
                    raise ServiceError("Gmail is not set up yet")
                message_id, thread = self.services.gmail.send(payload)
                self._set(job, "waiting", external_id=message_id, thread_id=thread)
                self.store.log("email sent", "ok", f"From {payload['from']} to {payload['to']}: {payload['subject']}", job["sub_id"], job["id"])
            else:
                if not self.services.phone:
                    raise ServiceError("Phone calls are not set up yet")
                call_id = self.services.phone.start(payload["to"], payload)
                self._set(job, "calling", external_id=call_id)
                self.store.log("call started", "ok", payload["to"], job["sub_id"], job["id"])
        except ServiceError as e:
            if e.sent_maybe:
                return self._unknown(job, str(e))
            self._set(job, "failed", note=str(e))
            self.store.log(f"{job['route']} failed", "error", str(e), job["sub_id"], job["id"])
            return self.ui.failed(job, str(e))
        asks.close(self.store, job["sub_id"])             # it has been answered, or asked again
        sub = self.store.sub(job["sub_id"])
        self._sub(sub["id"], status="waiting", route=job["route"], requested_at=sub["requested_at"] or self.store.now())
        self.ui.started(self.store.job(job["id"]))

    def _unknown(self, job, why):
        self._set(job, "unknown", note=why)
        self.store.log(f"{job['route']} may have gone out", "unknown", why, job["sub_id"], job["id"])
        self._sub(job["sub_id"], status="not_proven")
        self.ui.unknown(job, why)

    # stop ---------------------------------------------------------------------

    def stop(self, job_id):
        """Returns the sentence to show the user."""
        with self.store.tx():
            job = self.store.job(job_id)
            if not job:
                return "I can't find that job."
            self.store.run("UPDATE jobs SET stop_requested=1 WHERE id=?", job_id)
            self.store.log("stop pressed", job["status"], "", job["sub_id"], job_id)
            if job["status"] == "queued":
                self._set(job, "stopped")
                return "Stopped. Nothing was sent."
        if job["status"] == "calling":
            try:
                self.services.phone.stop(job["external_id"])
                self.store.log("call ended by stop", "ok", "", job["sub_id"], job_id)
                return "I ended the call. I'll check what was said before it stopped."
            except ServiceError as e:
                self.store.log("call could not be ended", "error", str(e), job["sub_id"], job_id)
                return "I couldn't end the call. It will stop at its time limit."
        if job["status"] in ("waiting", "sending"):
            return "It's already sent and I can't take it back. I'll keep watching for the reply."
        return "This one has already finished."

    # answers ------------------------------------------------------------------

    def _follow_call(self, job):
        s = self.services.phone.status(job["external_id"])
        if not s["ended"]:
            return                                        # _guard ends it when it takes far too long
        this, heard = job["external_id"], s["transcript"].strip()
        # The words come first. Whatever happens after this line, what was said is in the database.
        if heard:
            self._once(job, "call-transcript", "Company phone line", f"call:{this}", s["transcript"], checker.Verdict("supporting", "Saved when the call ended."))
        spent = ", ".join(x for x in (f"{s['seconds'] // 60} min {s['seconds'] % 60} s" if s.get("seconds") else "", f"${s['cost']:.2f}" if s.get("cost") else "") if x)
        self.store.log("call ended", s["reason"] or "ended", spent, job["sub_id"], job["id"])
        if s["kind"] == "never":
            self._set(job, "failed", note=s["why"])
            self._not_reached(job)
            return self.ui.failed(job, f"{s['why']}. Nobody was called.")
        if s["kind"] == "nobody":
            if job["attempts"] < self.cfg.max_call_attempts and not job["stop_requested"]:
                at = phone.next_try(json.loads(self.store.one("SELECT payload FROM approvals WHERE id=?", job["approval_id"])["payload"])["to"], self.store.clock())
                self._set(job, "queued", run_after=iso(at))
                self.store.log("call retry planned", "ok", f"Nobody answered. Trying again at {at:%H:%M} UTC on {at.day} {at:%B}.", job["sub_id"], job["id"])
                return self.ui.retrying(self.store.job(job["id"]))
            self._set(job, "failed", note="Nobody answered")
            self._not_reached(job)
            self.store.log("call gave up", "failed", "Nobody answered", job["sub_id"], job["id"])
            return self.ui.failed(job, "Nobody answered.")
        second = self._second_transcript(job, s["recording"])
        if s.get("whole"):
            self._keep_recording(job, s["whole"])
        verdict = checker.judge_call(s["transcript"], second, self.services.ai)
        self.store.run("UPDATE proof SET verdict=?, reason=?, reference=? WHERE external_id=?", verdict.status, verdict.reason, verdict.reference, f"call:{this}")
        self.look_for_asks(job["sub_id"], checker.company_side(s["transcript"]), verdict, last=True)
        self._set(job, "done", note=verdict.reason)
        self.settle(job["sub_id"], verdict, "company", job["id"])

    def _once(self, job, kind, source, external_id, text, verdict, **more):
        """Saves something from a call, unless a restart in the middle means it is already there."""
        if not self.store.one("SELECT 1 FROM proof WHERE external_id=?", external_id):
            self.save_proof(job["sub_id"], job["id"], "phone", kind, source, text, verdict, external_id=external_id, **more)

    def _not_reached(self, job):
        """As if this call had never been. An email that is still waiting for its answer keeps waiting."""
        before = self.store.one("SELECT route FROM jobs WHERE sub_id=? AND id!=? AND route IN ('email','gmail','own') AND status IN ('waiting','done','unknown') ORDER BY id DESC", job["sub_id"], job["id"])
        if before:
            return self._sub(job["sub_id"], status="waiting", route=before["route"])
        self._sub(job["sub_id"], status="active", route=None, requested_at=None)

    def _second_transcript(self, job, url):
        """Written down again by another service, from the company's side alone."""
        key = f"second:{job['external_id']}"
        old = self.store.one("SELECT text FROM proof WHERE external_id=?", key)
        if old:
            return old["text"]
        for last in (False, True):
            if not url or not self.services.ears:
                return None
            try:
                text = self.services.ears.transcribe(url)
            except ServiceError as e:
                if last:
                    self.store.log("second transcript failed", "error", str(e), job["sub_id"], job["id"])
                continue
            self._once(job, "second-transcript", "Second transcriber", key, text, checker.Verdict("supporting", "A separate transcript used to check the call."))
            self.store.log("second transcript made", "ok", "", job["sub_id"], job["id"])
            return text

    def _keep_recording(self, job, url):
        key = f"recording:{job['external_id']}"
        if self.store.one("SELECT 1 FROM proof WHERE external_id=?", key):
            return
        try:
            sound = self.services.phone.sound(url)
        except ServiceError as e:
            return self.store.log("recording not saved", "error", str(e), job["sub_id"], job["id"])
        name = f"proof/call-{job['id']}-{job['attempts']}.{'wav' if sound[:4] == b'RIFF' else 'mp3'}"
        (self.cfg.data_dir / "proof").mkdir(parents=True, exist_ok=True)
        (self.cfg.data_dir / name).write_bytes(sound)
        self._once(job, "recording", "Both voices", key, None, checker.Verdict("supporting", "The recording of the call."), file=name, digest=hashlib.sha256(sound).hexdigest())

    def _read_mail(self):
        # Companies often send "we got your email" first and the real answer later, so keep listening until it is proven.
        jobs = self.store.all("SELECT j.*, a.payload FROM jobs j JOIN approvals a ON a.id=j.approval_id JOIN subscriptions s ON s.id=j.sub_id "
                              "WHERE j.route IN ('email','own','gmail') AND j.status IN ('waiting','done','unknown') AND s.status IN ('waiting','not_proven') "
                              "AND j.started_at>? ORDER BY j.id DESC", iso(self.store.clock() - timedelta(days=LISTEN_DAYS)))
        if not jobs:
            return
        self._read_gmail([j for j in jobs if j["route"] in ("own", "gmail")])
        if not self.services.mail:
            return
        try:
            inbound = self.services.mail.inbound()
            for m in reversed(inbound):
                if self.store.one("SELECT 1 FROM proof WHERE external_id=?", m["id"]):
                    continue
                job = next((j for j in jobs if (m["thread"] and m["thread"] == j["thread_id"])
                            or (_tag(j) and _tag(j) in m["subject"].upper())), None)
                if job and self.store.sub(job["sub_id"])["status"] in ("waiting", "not_proven"):
                    self._judge_reply(job, m, self.services.mail.text(m["id"]))
            self.down.discard("inbox")
        except ServiceError as e:
            self._mail_trouble(e, "inbox")

    def _mail_trouble(self, err, which):
        if which not in self.down:                       # say it once, not every few seconds
            self.store.log("inbox check failed", "error", str(err))
        self.down.add(which)

    def _read_gmail(self, jobs):
        """The company answers the owner, so with Gmail connected the answer is right there."""
        mine = self.services.gmail.addresses if jobs and self.services.gmail else []
        for gmail in self.services.gmail.boxes if mine else []:
            ours = [j for j in jobs if json.loads(j["payload"]).get("from", gmail.address) == gmail.address]       # sent from here, or by hand from anywhere
            if ours:
                self._read_box(gmail, ours, mine)

    def _read_box(self, gmail, jobs, mine):
        try:
            new = gmail.replies([_tag(j) for j in jobs if _tag(j)], {j["thread_id"] for j in jobs if j["route"] == "gmail" and j["thread_id"]})
            if new is None:
                return
            for i in new:
                if i in self.own_mail or self.store.one("SELECT 1 FROM proof WHERE external_id=?", i) or any(i == j["external_id"] for j in jobs):
                    continue
                m = gmail.read(i)
                job = next((j for j in jobs if (_tag(j) and _tag(j) in m["subject"].upper()) or (m["thread"] and m["thread"] == j["thread_id"])), None)
                if checker.address(m["from"]) in mine:
                    self.own_mail.add(i)                  # what the owner wrote themselves
                elif job and self.store.sub(job["sub_id"])["status"] in ("waiting", "not_proven"):
                    self._judge_reply(job, m, m["text"])
            self.down.discard(gmail.address)
            self.store.put("mail_checked", self.store.now())      # only after it really worked
        except ServiceError as e:
            self._mail_trouble(e, gmail.address)

    def _judge_reply(self, job, m, text):
        contact, ours = json.loads(job["payload"])["to"], _tag(job)
        # Our own code, quoted back to us, is not the company's reference number.
        judged = re.sub(re.escape(ours), "", text, flags=re.I) if ours else text
        asked = json.loads(job["payload"])
        if job["route"] in ("own", "gmail") and not checker.same_company(m["from"], contact) and (
                checker.address(m["from"]) in (asked["email"].lower(), asked.get("from"))
                or (text.lstrip().startswith("Hello") and "so my assistant gets a copy" in text)):   # sent from another of their addresses
            return self._from_owner(job, m, text, judged)
        verdict = checker.judge_email(judged, m["from"], contact, self.services.ai)
        self.store.log("reply received", "ok", f"From {m['from']}", job["sub_id"], job["id"])
        self.save_proof(job["sub_id"], job["id"], "email", "email-reply", m["from"], text, verdict, external_id=m["id"])
        if not checker.same_company(m["from"], contact):
            return self.ui.stranger(job, m["from"])       # keep waiting for the real company
        self.look_for_asks(job["sub_id"], judged, verdict)
        self._learn(job, {checker.PENDING: "asked", checker.CANCELLED: "cancelled"}.get(verdict.status, "unclear"), judged)
        if verdict.status == checker.PENDING:
            if self.services.box:
                self.pack(job["sub_id"], quiet=True)
            return self.ui.pending(job, verdict)
        self._set(job, "done", note=verdict.reason)
        self.settle(job["sub_id"], verdict, "company", job["id"])

    def _learn(self, job, end, text=None):
        """Adds to what everybody knows about this company, if we wrote to an address from its own website."""
        sub = self.store.sub(job["sub_id"])
        known = self.store.one("SELECT * FROM companies WHERE company_key=?", sub["company_key"].partition("#")[0])
        if self.cfg.practice or not known or known["added_by"] != "web" or json.loads(job["payload"]).get("to") not in (known["email"], known["phone"]):
            return
        asked = datetime.strptime(job["started_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        days = None if text is None else round((self.store.clock() - asked).total_seconds() / 86400, 1)
        self.lesson(job, sub, end, days, next((name for name, pattern in checker.TRAPS.items() if re.search(pattern, text or "", re.I)), ""))

    def _from_owner(self, job, m, text, judged):
        """Our copy of what the owner sent, or a reply they forwarded."""
        reply = checker.forwarded(judged)
        verdict = checker.judge_text(reply) if reply else checker.Verdict("supporting", "The copy of the email you sent.")
        self.save_proof(job["sub_id"], job["id"], "own", "forwarded-reply" if reply else "sent-copy", m["from"] + (", forwarded by you" if reply else ""),
                        reply or text, verdict, external_id=m["id"])
        if m["thread"] and not self.store.job(job["id"])["thread_id"]:
            self.store.run("UPDATE jobs SET thread_id=? WHERE id=?", m["thread"], job["id"])
        if not reply:
            return self.store.log("your email arrived", "ok", "I got the copy, so I can see what you sent.", job["sub_id"], job["id"])
        self.look_for_asks(job["sub_id"], reply, verdict)
        if verdict.status != checker.PENDING:
            self._set(job, "done", note=verdict.reason)
            self.settle(job["sub_id"], verdict, "user", job["id"])
        else:
            self.ui.pending(job, verdict)

    def look_for_asks(self, sub_id, text, verdict, last=False):
        """Notes what the company wants from the person. Never changes the verdict."""
        proof = self.store.one("SELECT max(id) i FROM proof WHERE sub_id=?", sub_id)["i"]
        if verdict.status == checker.CANCELLED:
            return asks.close(self.store, sub_id)
        asks.save(self.store, sub_id, proof, asks.find(text, self.services.ai, last))

    def save_proof(self, sub_id, job_id, route, kind, source, text, verdict, external_id=None, file=None, digest=None):
        digest = digest or hashlib.sha256((text or "").encode()).hexdigest()
        self.store.run("INSERT INTO proof(sub_id,job_id,route,kind,source,external_id,text,file,sha256,reference,"
                       "verdict,reason,practice,at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", sub_id, job_id, route, kind, source,
                       external_id, text, file, digest, verdict.reference, verdict.status, verdict.reason,
                       int(self.cfg.practice), self.store.now())
        self.store.log("proof saved", verdict.status, f"{kind}: {verdict.reason}", sub_id, job_id)
        self.saved()

    def settle(self, sub_id, verdict, by, job_id=None):
        sub = self.store.sub(sub_id)
        with self.store.tx():
            if verdict.status == checker.CANCELLED:
                self._sub(sub_id, status="cancelled", confirmed_at=self.store.now(), confirmed_by=by,
                          requested_at=sub["requested_at"] or self.store.now())
                due = max(date.fromisoformat(sub["next_bill"]), date.fromisoformat(self.store.now()[:10])) + timedelta(days=GRACE + 1)
                self.store.run("INSERT INTO reminders(sub_id,kind,due,text) VALUES(?,?,?,?)", sub_id, "statement",
                               due.isoformat(), f"Time to check that {sub['company']} really stopped billing you.")
            else:
                self._sub(sub_id, status="not_proven" if verdict.status == checker.NOT_PROVEN else "waiting")
            self.store.log("checker decided", verdict.status, verdict.reason, sub_id, job_id)
        self.ui.verdict(self.store.sub(sub_id), verdict)
        if verdict.status == checker.CANCELLED:
            self.pack(sub_id)
        elif self.services.box:
            self.pack(sub_id, quiet=True)                 # what they said is worth keeping, even if it isn't a yes

    # evidence -----------------------------------------------------------------

    def pack(self, sub_id, letter=None, quiet=False):
        name, content = evidence.build(self.store, self.cfg, sub_id, letter)
        folder = self.cfg.data_dir / "evidence"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
        self.store.log("evidence pack made", "ok", f"{name} sha256 {hashlib.sha256(content).hexdigest()}", sub_id)
        boxed = None
        if self.services.box:
            try:
                where = ("Tollbane", "Proof", self.store.sub(sub_id)["company"])
                file_id = self.services.box.put(where, name, content)
                self.services.box.put(where, name.removesuffix(".zip") + " receipt.html", evidence.receipt(content))
                boxed = True
                self.store.log("evidence copied to Box", "ok", f"Box file {file_id}", sub_id)
            except ServiceError as e:
                boxed = False
                self.store.log("evidence copied to Box", "error", str(e), sub_id)
        if not quiet:
            self.ui.evidence(self.store.sub(sub_id), name, content, boxed)

    def _dispute(self, job):
        sub = self.store.sub(job["sub_id"])
        name = (self.store.get("profile") or {}).get("name", "")
        self.pack(sub["id"], evidence.dispute_letter(self.store, sub, name))
        self._set(job, "done")
        self.store.log("dispute pack ready", "ok", "Not sent. The owner takes it to the bank.", sub["id"], job["id"])

    def _nudge(self):
        """Most companies take days. The person hears about the silence a few times, and once more when Tollbane stops listening."""
        for job in self.store.all("SELECT j.*, a.payload FROM jobs j JOIN approvals a ON a.id=j.approval_id JOIN subscriptions s ON s.id=j.sub_id WHERE j.status='waiting' AND s.status='waiting' AND j.nudged<? AND j.started_at<=?",
                                  len(SILENT) + 1, iso(self.store.clock() - timedelta(days=self.cfg.nudge_days))):
            days = (self.store.clock() - datetime.strptime(job["started_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).days
            steps = [self.cfg.nudge_days, *SILENT[1:], LISTEN_DAYS]
            now = sum(days >= d for d in steps)
            if now <= job["nudged"]:
                continue
            self.store.run("UPDATE jobs SET nudged=? WHERE id=?", now, job["id"])
            self.store.log("no reply yet", "waiting", f"{days} days", job["sub_id"], job["id"])
            if not job["nudged"]:
                self._learn(job, "silent")
            self.ui.silent(job, days, over=days >= LISTEN_DAYS)

    def _open(self):
        """What is waiting for the person, as (kind, id, since when, hours to wait before each reminder, sentence)."""
        now = self.store.now()
        for a in self.store.all("SELECT a.*, s.company FROM approvals a JOIN subscriptions s ON s.id=a.sub_id WHERE a.status='pending' AND a.expires_at>?", now):
            yield "yes", a["id"], a["created_at"], (3,), f"{a['company']} is waiting for your yes. It runs out at {a['expires_at'][11:16]} UTC, and nothing is sent without it."
        for s in self.store.all("SELECT * FROM subscriptions WHERE status IN ('active','waiting','not_proven')"):
            if self.store.one("SELECT 1 FROM approvals WHERE sub_id=? AND status='pending' AND expires_at>?", s["id"], now) or self.store.one("SELECT 1 FROM jobs WHERE sub_id=? AND status IN ('queued','sending','calling')", s["id"]):
                continue
            name, asked = s["company"], asks.still(self.store, s["id"]) if s["status"] != "active" else []
            last = self.store.one("SELECT at, result FROM activity WHERE sub_id=? AND action IN ('choice','approved') ORDER BY id DESC", s["id"])
            if asked:
                yield "needs", s["id"], asked[0]["at"], AFTER, f"{name} needs an answer from you before it can be cancelled."
            elif s["status"] == "not_proven":
                heard = self.store.one("SELECT max(at) at FROM activity WHERE sub_id=?", s["id"])["at"]
                yield "proof", s["id"], heard or s["requested_at"] or now, AFTER[1:], f"{name} never clearly said it’s cancelled, so you may still be charged."
            elif s["status"] == "waiting" and s["route"] == "self":
                yield "self", s["id"], s["requested_at"] or now, AFTER, f"Have you cancelled {name} yet? Show Tollbane what they said, and it keeps your proof."
            elif s["status"] == "active" and last and last["result"] in ("cancel", "yes"):
                yield "choice", s["id"], last["at"], AFTER, f"You chose to cancel {name}, but it isn’t done yet."

    def _remind(self):
        """Something they haven't dealt with is mentioned again, a few times at most, and all in one message."""
        now = self.store.clock()
        if self.look and now < self.look:
            return
        self.look = now + timedelta(minutes=5)
        before, after, due = self.store.get("reminded") or {}, {}, []
        for kind, i, since, hours, text in self._open():
            key = f"{kind}:{i}:{since}"
            age = (now - datetime.strptime(since, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 3600
            passed, said = sum(age >= h for h in hours), before.get(key, 0)
            after[key] = max(passed, said)
            if passed > said:
                due.append((kind, i, text))
        if after != before:
            self.store.put("reminded", after)             # first, so a problem while sending never repeats it
        if due:
            self.ui.remind(due)
            self.store.log("reminder sent", "ok", " ".join(text for *_, text in due)[:400])
