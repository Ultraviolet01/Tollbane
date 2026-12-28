"use strict";
const $ = (s, el = document) => el.querySelector(s), all = (s) => [...document.querySelectorAll(s)];

// A logo that isn't there leaves the first letter showing.
all("img[data-logo]").forEach((i) => {
  const show = () => i.classList.toggle("on", i.naturalWidth > 0);
  i.addEventListener("load", show);
  show();
});

// Front page: tap a reply, see if it counts.
all("[data-try]").forEach((b) => b.addEventListener("click", () => {
  all("[data-try]").forEach((x) => x.setAttribute("aria-pressed", x === b));
  all("[data-ans]").forEach((a) => { a.hidden = a.dataset.ans !== b.dataset.try; });
}));

// Asks the server every two seconds while the page is showing, and again as soon as you come back to it.
function watch(url, changed) {
  let timer;
  const ask = async () => {
    clearTimeout(timer);
    if (document.hidden) return;
    try {
      const r = await fetch(url, { cache: "no-store" });
      if (r.redirected) return location.reload();     // signed out meanwhile
      if (r.ok && changed(await r.json())) return;
    } catch { /* offline for a moment: ask again */ }
    timer = setTimeout(ask, 2000);
  };
  document.addEventListener("visibilitychange", ask);
  timer = setTimeout(ask, 2000);
}
const waiting = $("[data-wait]"), live = $("[data-watch]");
if (waiting) watch("/login/state", ({ state }) => state !== waiting.dataset.wait && (location.replace(waiting.dataset.back || "/login"), true));
if (live) watch(live.dataset.watch, ({ mark, read, total }) => {
  if (total && "progress" in live.dataset) {
    $("[data-count]", live).textContent = `${read} of ${total}`;
    $(".meter i", live).style.width = `${Math.max(4, 100 * read / total)}%`;
    $(".meter", live).setAttribute("aria-valuenow", Math.round(100 * read / total));
  }
  return mark !== live.dataset.mark && (location.reload(), true);
});

// The countdown before anything is sent.
const ring = $("[data-left]");
if (ring) {
  const end = Date.now() + ring.dataset.left * 1000, of = +ring.dataset.of;
  const step = () => {
    const left = Math.max(0, Math.ceil((end - Date.now()) / 1000));
    $("span", ring).textContent = left;
    $("[data-arc]", ring).setAttribute("stroke-dasharray", `${100 * left / of} 100`);
    if (left) setTimeout(step, 250);
  };
  step();
}

// A button is pressed once, and says what it is doing if that takes a while.
document.addEventListener("submit", (ev) => {
  const form = ev.target, b = $("button:not([type=button])", form);
  if (form.dataset.upload || !b) return;
  if (form.dataset.sent) return ev.preventDefault();
  form.dataset.sent = 1;
  if (form.dataset.busy) $("span", b).textContent = form.dataset.busy;
  b.setAttribute("aria-disabled", "true");
});
window.addEventListener("pageshow", (ev) => { if (ev.persisted) location.reload(); });

// Saying how a call went, instead of typing it.
const mic = $("[data-mic]");
if (mic && navigator.mediaDevices && window.MediaRecorder) {
  const button = $("button", mic), label = $("span", button), note = $("p", mic), box = $("textarea", mic.closest("form"));
  let rec, stop;
  mic.hidden = false;
  button.addEventListener("click", async () => {
    if (rec) return rec.stop();
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch { note.textContent = "The microphone isn’t allowed. Please type it instead."; return; }
    const parts = [];
    rec = new MediaRecorder(stream, { audioBitsPerSecond: 32000 });
    rec.addEventListener("dataavailable", (ev) => parts.push(ev.data));
    rec.addEventListener("stop", async () => {
      clearTimeout(stop);
      stream.getTracks().forEach((t) => t.stop());
      label.textContent = "Listening back…";
      button.disabled = true;
      let answer = {};
      try {
        const r = await fetch("/listen", { method: "POST", body: new Blob(parts, { type: rec.mimeType }), headers: { "X-Token": mic.dataset.token } });
        answer = await r.json();
      } catch { answer.error = "It didn’t arrive. Please try again, or type it."; }
      if (answer.text) box.value = `${box.value} ${answer.text}`.trim().slice(0, 2000);
      note.textContent = answer.text ? "Please check the words above before you save." : answer.error || "Something went wrong. Please type it instead.";
      label.textContent = "Say it instead";
      button.disabled = false;
      rec = null;
    });
    rec.start();
    label.textContent = "Stop";
    note.textContent = "Listening. Say what they told you.";
    stop = setTimeout(() => rec && rec.state === "recording" && rec.stop(), 60000);
  });
}

// Sending a statement.
const drop = $("[data-upload]");
if (drop) {
  const error = $("[data-error]"), status = $("[data-status]"), input = $("input", drop);
  const say = (text) => { error.textContent = text; error.hidden = !text; };
  const send = async (file) => {
    if (!file || !status.hidden) return;
    say("");
    if (file.size > 15000000) return say("That file is over 15 MB. Please send one statement at a time.");
    status.hidden = false;
    let answer = {};
    try {
      const r = await fetch(drop.dataset.upload, { method: "POST", body: file, headers: { "X-Token": drop.dataset.token, "X-File-Name": encodeURIComponent(file.name) } });
      answer = await r.json();
    } catch { answer.error = "The file didn’t arrive. Please try again."; }
    if (answer.go) return location.assign(answer.go);
    status.hidden = true;
    input.value = "";
    say(answer.error || "Something went wrong. Please try again.");
  };
  input.addEventListener("change", () => send(input.files[0]));
  ["dragover", "dragleave", "drop"].forEach((n) => drop.addEventListener(n, (ev) => { ev.preventDefault(); drop.classList.toggle("over", n === "dragover"); }));
  drop.addEventListener("drop", (ev) => send(ev.dataTransfer.files[0]));
}

// Their website, live. Taps and typing go to it, and nothing is kept here.
const site = $("[data-site]");
if (site) {
  const shot = $("[data-live]", site), words = $("[data-words]", site), note = $("[data-note]", site), url = site.dataset.site;
  let mark = "", busy = 0;
  const see = (now) => {
    if (now.over) return location.reload();
    if (now.error) { note.textContent = now.error; note.hidden = false; return; }
    if (now.mark === mark) return;
    mark = now.mark;
    shot.src = `${url}/shot?${mark}`;
    $("[data-host]", site).textContent = now.host;
    note.textContent = now.note;
    note.hidden = !now.note;
    words.type = now.typing === "password" ? "password" : "text";
  };
  const send = async (what) => {
    shot.classList.toggle("wait", ++busy > 0);
    try {
      const r = await fetch(`${url}/do`, { method: "POST", body: JSON.stringify(what), headers: { "X-Token": site.dataset.token } });
      if (r.redirected || r.status === 403) return location.reload();
      see(await r.json());
    } catch { see({ error: "That didn’t arrive. Please try again." }); }
    shot.classList.toggle("wait", --busy > 0);
  };
  shot.addEventListener("click", (ev) => { const b = shot.getBoundingClientRect(); send({ do: "tap", x: (ev.clientX - b.left) / b.width, y: (ev.clientY - b.top) / b.height }); });
  $("[data-keys]", site).addEventListener("submit", (ev) => { ev.preventDefault(); if (words.value) send({ do: "type", text: words.value }); words.value = ""; });
  all("[data-key]").forEach((b) => b.addEventListener("click", () => send({ do: "key", key: b.dataset.key })));
  all("[data-scroll]").forEach((b) => b.addEventListener("click", () => send({ do: "scroll", way: +b.dataset.scroll })));
  $("[data-back]", site).addEventListener("click", () => send({ do: "back" }));
  setInterval(async () => { if (document.hidden || busy) return; try { const r = await fetch(`${url}/state`, { cache: "no-store" }); if (r.redirected) return location.reload(); see(await r.json()); } catch { /* offline for a moment */ } }, 1500);
}
