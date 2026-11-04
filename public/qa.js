// Live Q&A pad: the guests' page (/qa/<code>) and the admin's big screen.
// Checks for changes every 1.5 s. A guest's question is saved while they type, so everyone sees it being written.

const root = document.getElementById("qa");
const list = document.getElementById("qa-list");
const typingList = document.getElementById("qa-typing");
const errorLine = document.getElementById("qa-error");
const removeUrl = root.dataset.remove;  // only on the admin screen
const POLL_MS = 1500, HIDDEN_POLL_MS = 6000, DRAFT_SECONDS = 30;
const entries = new Map();
let version = 0, clockOffset = 0, myDraft = null, stopped = false;

function say(text) { if (errorLine) { errorLine.textContent = text; errorLine.hidden = !text; } }

// Text is only ever set with textContent, so nothing a guest types can become a link or code on anyone's screen.
function item(e) {
  const li = document.createElement("li");
  li.className = "qa-item" + (e.status === "typing" ? " typing" : "");
  const text = document.createElement("p");
  text.textContent = e.body;
  const who = document.createElement("small");
  who.textContent = (e.author || "Guest") + (e.status === "typing" ? " is typing…" : "");
  li.append(text, who);
  if (removeUrl) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "qa-remove"; b.title = "Remove this question"; b.textContent = "×";
    b.setAttribute("aria-label", "Remove this question");
    b.addEventListener("click", () => remove(e.id));
    li.append(b);
  }
  return li;
}

function render() {
  const now = Date.now() / 1000 + clockOffset;
  const sent = [], typing = [];
  for (const e of entries.values()) {
    if (e.status === "sent") sent.push(e);
    else if (e.id !== myDraft && e.body && now - e.updated < DRAFT_SECONDS) typing.push(e);  // stale drafts fade out
  }
  sent.sort((a, b) => b.sent - a.sent);  // newest first
  list.replaceChildren(...sent.map(item));
  typingList.replaceChildren(...typing.map(item));
  document.getElementById("qa-count").textContent = sent.length;
  document.getElementById("qa-empty").hidden = sent.length + typing.length > 0;
}

async function poll() {
  try {
    const response = await fetch(`${root.dataset.feed}?since=${version}`);
    const data = await response.json();
    if (!data.open && !removeUrl) return closed();
    clockOffset = data.now - Date.now() / 1000;
    for (const e of data.entries) e.status === "removed" ? entries.delete(e.id) : entries.set(e.id, e);
    version = data.version;
    render();
  } catch { /* offline for a moment: try again on the next round */ }
  if (!stopped) setTimeout(poll, document.hidden ? HIDDEN_POLL_MS : POLL_MS);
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
document.querySelector("[data-fullscreen]")?.addEventListener("click", () =>
  document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen());

// --- Guest page: type and send ---
const form = document.getElementById("qa-form");
if (form) {
  const nameInput = document.getElementById("qa-name");
  const textInput = document.getElementById("qa-text");
  const NAME_RE = /^\p{L}+\.?(?:[ '’-]\p{L}+\.?)*$/u;  // same rule as the server
  const store = (key, value) => { try { value === undefined ? (value = localStorage.getItem(key)) : localStorage.setItem(key, value); } catch { /* private mode */ } return value; };
  // A random key for this phone, so only it can change its own draft.
  let token = store("qa-token");
  if (!token) token = store("qa-token", [...crypto.getRandomValues(new Uint8Array(24))].map((b) => b.toString(16).padStart(2, "0")).join(""));
  nameInput.value = store("qa-name") || "";

  const cleanName = () => nameInput.value.normalize("NFC").trim().replace(/\s+/g, " ");
  const nameOk = () => !cleanName() || (cleanName().length <= 32 && NAME_RE.test(cleanName()));
  let queue = Promise.resolve(), timer;

  // Saves run one after another, each using the latest draft id.
  function save(send) {
    queue = queue.then(async () => {
      if (!nameOk()) return;
      const body = new FormData();
      body.append("token", token); body.append("id", myDraft ?? ""); body.append("name", cleanName());
      body.append("text", textInput.value); body.append("send", send ? "1" : "0");
      try {
        const response = await fetch(root.dataset.type, { method: "POST", body });
        const data = await response.json();
        if (data.error) return say(data.error);
        say("");
        myDraft = data.id;
        if (send && data.status === "sent") { textInput.value = ""; updateChars(); }
      } catch { say("Connection problem – check your internet and try again."); }
    });
    return queue;
  }

  const updateChars = () => (document.getElementById("qa-chars").textContent = `${textInput.value.length}/300`);
  textInput.addEventListener("input", () => { updateChars(); clearTimeout(timer); timer = setTimeout(() => save(false), 300); });
  nameInput.addEventListener("input", () => {
    document.getElementById("qa-name-error").hidden = nameOk();
    store("qa-name", cleanName());
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!textInput.value.trim() || !nameOk()) return;
    clearTimeout(timer);
    save(true);
  });
}

poll();
