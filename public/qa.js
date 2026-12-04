// Live Q&A pad: the guests' page (/qa/<code>) and the admin's big screen.
// The big screen checks for changes every 0.5 s; phones every 1 s (2 s when nothing has happened for a while).
// A guest's question is saved while they type, about three times a second, so everyone sees it being written.

const root = document.getElementById("qa");
const list = document.getElementById("qa-list");
const typingList = document.getElementById("qa-typing");
const errorLine = document.getElementById("qa-error");
const removeUrl = root.dataset.remove;  // only on the admin screen
const controlUrl = root.dataset.control;  // only on the moderator's controls
const POLL_MS = 1000, QUIET_POLL_MS = 2000, QUIET_AFTER_MS = 20000, HIDDEN_POLL_MS = 6000, DRAFT_SECONDS = 30;
const SCREEN_POLL_MS = 500;  // only one big screen, so it can afford to look often
const SAVE_EVERY_MS = 300;
const entries = new Map();
let version = 0, clockOffset = 0, myDraft = null, stopped = false, lastChange = Date.now();
let display = "all", shown = null;  // set by the moderator: every question, the QR code only, or one question

function say(text) { if (errorLine) { errorLine.textContent = text; errorLine.hidden = !text; } }

// One element per question, kept between checks: only changed text is updated, so nothing flickers or jumps.
// Text is only ever set with textContent, so nothing a guest types can become a link or code on anyone's screen.
const elements = new Map();
function item(e) {
  let li = elements.get(e.id);
  if (!li) {
    li = document.createElement("li");
    li.append(document.createElement("p"), document.createElement("small"));
    if (removeUrl) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "qa-remove"; b.title = "Remove this question"; b.textContent = "×";
      b.setAttribute("aria-label", "Remove this question");
      b.addEventListener("click", () => remove(e.id));
      li.append(b);
    }
    if (controlUrl) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "btn btn-sm qa-show"; b.textContent = "Show";
      b.addEventListener("click", () => (display === "one" && shown === e.id ? setDisplay("all") : setDisplay("one", e.id)));
      li.append(b);
    }
    elements.set(e.id, li);
  }
  const isShown = controlUrl && display === "one" && shown === e.id;
  const className = "qa-item" + (e.status === "typing" ? " typing" : "") + (isShown ? " shown" : "");
  if (controlUrl) li.querySelector(".qa-show").textContent = isShown ? "On screen – hide" : "Show";
  if (li.className !== className) li.className = className;
  const [text, note] = li.children;
  if (text.textContent !== e.body) text.textContent = e.body;
  const label = e.status === "typing" ? "Someone is typing…" : "";
  if (note.textContent !== label) { note.textContent = label; note.hidden = !label; }
  return li;
}

// Put the elements in order, moving only those that are out of place (moving restarts the appear animation).
function place(ul, wanted) {
  wanted.forEach((li, i) => { if (ul.children[i] !== li) ul.insertBefore(li, ul.children[i] || null); });
  while (ul.children.length > wanted.length) ul.lastElementChild.remove();
}

function render() {
  const now = Date.now() / 1000 + clockOffset;
  const sent = [], typing = [];
  for (const e of entries.values()) {
    if (e.status === "sent") sent.push(e);
    else if (e.id !== myDraft && e.body && now - e.updated < DRAFT_SECONDS) typing.push(e);  // stale drafts fade out
  }
  sent.sort((a, b) => b.sent - a.sent);  // newest first
  typing.sort((a, b) => a.id - b.id);
  const count = document.getElementById("qa-count");
  if (count.textContent !== String(sent.length)) count.textContent = sent.length;
  // The big screen and phones follow the moderator; the moderator's own controls always list everything.
  // shortcut: hidden questions still reach phones (only not drawn); filter in the feed if they must stay secret.
  const mode = controlUrl ? "all" : display;
  const onScreen = mode === "one" ? sent.filter((e) => e.id === shown) : sent;
  const qrOnly = mode === "qr" || (mode === "one" && !onScreen.length);
  root.classList.toggle("qa-only-qr", qrOnly);
  root.classList.toggle("qa-one", mode === "one" && !qrOnly);
  place(list, qrOnly ? [] : onScreen.map(item));
  place(typingList, mode === "all" ? typing.map(item) : []);
  for (const id of elements.keys()) if (!entries.has(id)) elements.delete(id);
  document.getElementById("qa-empty").hidden = sent.length + typing.length > 0;
  const hint = document.getElementById("qa-hint");
  if (hint) hint.textContent = mode === "all" ? "Questions are anonymous. Everyone sees yours as you type it."
                                              : "Questions are anonymous. The moderator sees yours and picks which to answer.";
  if (controlUrl) {
    document.querySelectorAll("[data-mode]").forEach((b) => b.classList.toggle("btn-primary", b.dataset.mode === display));
    document.querySelector('[data-mode="one"]').disabled = display !== "one";
  }
}

async function poll() {
  try {
    const response = await fetch(`${root.dataset.feed}?since=${version}`);
    const data = await response.json();
    if (!data.open && !removeUrl) return closed();
    clockOffset = data.now - Date.now() / 1000;
    for (const e of data.entries) e.status === "removed" ? entries.delete(e.id) : entries.set(e.id, e);
    if (data.version > version) lastChange = Date.now();  // the feed repeats recent entries, so count new versions only
    version = data.version;
    if (Date.now() > pendingUntil) { display = data.display || "all"; shown = data.shown; }
    render();
  } catch { /* offline for a moment: try again on the next round */ }
  const quiet = Date.now() - lastChange > QUIET_AFTER_MS;
  if (!stopped) setTimeout(poll, document.hidden ? HIDDEN_POLL_MS : removeUrl ? SCREEN_POLL_MS : quiet ? QUIET_POLL_MS : POLL_MS);
}

// Admin screen: put the YPF emblem in the middle of the QR code, on screen and in the download.
// The code is made with the highest error correction, so it still scans with the middle covered.
const qrImage = document.querySelector(".qa-qr"), qrDownload = document.querySelector("[data-qr-png]");
if (qrImage && qrDownload) {
  const code = new Image(), logo = new Image();
  let loaded = 0;
  code.onload = logo.onload = () => {
    if (++loaded < 2) return;
    const canvas = document.createElement("canvas");
    canvas.width = code.width; canvas.height = code.height;
    const g = canvas.getContext("2d");
    g.drawImage(code, 0, 0);
    const size = canvas.width * 0.2, pad = size * 0.12, at = (canvas.width - size) / 2;
    g.fillStyle = "#fff";
    g.beginPath();
    g.roundRect ? g.roundRect(at - pad, at - pad, size + 2 * pad, size + 2 * pad, pad) : g.rect(at - pad, at - pad, size + 2 * pad, size + 2 * pad);
    g.fill();
    g.drawImage(logo, at, at, size, size);
    qrImage.src = qrDownload.href = canvas.toDataURL("image/png");
  };
  code.src = qrDownload.href;
  logo.src = "/img/emblem.png";
}

function closed() {
  stopped = true;
  const form = document.getElementById("qa-form");
  if (form) form.querySelectorAll("input, textarea, button").forEach((el) => (el.disabled = true));
  say("This Q&A has closed. Thank you for taking part!");
}

// --- Admin screen: remove a question, full screen ---
async function remove(id) {
  const response = await fetch(removeUrl.replace(/0$/, id), { method: "POST", headers: { "X-CSRF": root.dataset.csrf } });
  if (response.redirected || !response.ok) return say("Could not remove it – your login may have timed out. Log in again in another tab.");
  entries.delete(id); render();
}

// --- Moderator controls: choose what the big screen and phones show ---
let pendingUntil = 0;  // just after a change, an older (cached) feed answer must not undo it on this screen
async function setDisplay(mode, entry) {
  display = mode; shown = entry ?? null; pendingUntil = Date.now() + 2500; render();
  const body = new FormData();
  body.append("mode", mode); if (entry) body.append("entry", entry);
  try {
    const response = await fetch(controlUrl, { method: "POST", body, headers: { "X-CSRF": root.dataset.csrf } });
    if (response.redirected || !response.ok) say("Could not change the screen – your login may have timed out. Log in again in another tab.");
    else say("");
  } catch { say("Connection problem – the screen was not changed. Try again."); }
}
document.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => setDisplay(b.dataset.mode, b.dataset.mode === "one" ? shown : null)));
document.querySelector("[data-fullscreen]")?.addEventListener("click", () =>
  document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen());

// --- Guest page: type and send ---
const form = document.getElementById("qa-form");
if (form) {
  const textInput = document.getElementById("qa-text");
  const store = (key, value) => { try { value === undefined ? (value = localStorage.getItem(key)) : localStorage.setItem(key, value); } catch { /* private mode */ } return value; };
  // A random key for this phone, so only it can change its own draft.
  let token = store("qa-token");
  if (!token) token = store("qa-token", [...crypto.getRandomValues(new Uint8Array(24))].map((b) => b.toString(16).padStart(2, "0")).join(""));
  let queue = Promise.resolve(), timer = null, draftWaiting = false;

  // Saves run one after another, each sending the latest text and draft id. On a slow connection they never pile up:
  // while one draft save is already waiting, more typing just updates what that save will send.
  function save(send) {
    if (!send && draftWaiting) return queue;
    draftWaiting = !send;
    queue = queue.then(async () => {
      if (!send) draftWaiting = false;
      const text = textInput.value;
      const body = new FormData();
      body.append("token", token); body.append("id", myDraft ?? "");
      body.append("text", text); body.append("send", send ? "1" : "0");
      try {
        const response = await fetch(root.dataset.type, { method: "POST", body });
        const data = await response.json();
        if (data.error) return say(data.error);
        say("");
        myDraft = data.id;
        if (send && data.status === "sent" && textInput.value === text) { textInput.value = ""; updateChars(); }
      } catch { say("Connection problem – check your internet and try again."); }
    });
    return queue;
  }

  const updateChars = () => (document.getElementById("qa-chars").textContent = `${textInput.value.length}/300`);
  // While typing, save at most every half second (others see the text flow, not jump after a pause).
  textInput.addEventListener("input", () => {
    updateChars();
    timer ??= setTimeout(() => { timer = null; save(false); }, SAVE_EVERY_MS);
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!textInput.value.trim()) return;
    clearTimeout(timer); timer = null;
    save(true);
  });
}

poll();
