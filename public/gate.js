// Gate check-in page: search, check in, undo, and live counts.
const box = document.getElementById("gate-search");
const results = document.getElementById("gate-results");
const note = document.getElementById("gate-message");
let timer;

box.addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(search, 200);
});

async function search() {
  const q = box.value.trim();
  if (q.length < 2) { results.replaceChildren(); return; }
  const response = await fetch("/gate/search?q=" + encodeURIComponent(q));
  if (!response.ok) { show("Search failed. Check the internet connection and try again.", "error"); return; }
  const guests = await response.json();
  if (box.value.trim() !== q) return; // a newer search is on its way
  if (!guests.length) { results.textContent = "No guest found with that name."; return; }
  results.replaceChildren(...guests.map(guestRow));
}

// Built with textContent (never innerHTML) so names can't inject HTML.
function guestRow(g) {
  const row = document.createElement("div");
  row.className = "guest " + g.status;
  const who = document.createElement("div");
  const name = document.createElement("strong");
  name.textContent = g.name;
  const info = document.createElement("span");
  info.className = "muted";
  info.textContent = g.phone_end ? ` · phone …${g.phone_end}` : "";
  who.append(name, info);
  if (g.checked_in) {
    const when = document.createElement("div");
    when.className = "good";
    when.textContent = "Checked in " + g.checked_in;
    who.append(when);
  }
  const actions = document.createElement("div");
  actions.className = "actions";
  if (g.status === "registered") {
    actions.append(button("Check in", "big-action", () => act("checkin", g)));
  } else if (g.status === "checked_in") {
    actions.append(button("Undo", "undo", () => {
      if (confirm(`Undo the check-in for ${g.name}?`)) act("undo", g);
    }));
  } else if (GATE.isAdmin) {
    const register = document.createElement("a");
    register.className = "button";
    register.href = "/gate/register?ticket=" + g.id;
    register.textContent = "Register now";
    actions.append(register);
    if (g.has_email) actions.append(button("Resend link", "undo", () => resend(g)));
  } else {
    const wait = document.createElement("span");
    wait.className = "bad";
    wait.textContent = "Not registered – ask an admin";
    actions.append(wait);
  }
  row.append(who, actions);
  return row;
}

function button(text, cls, onClick) {
  const b = document.createElement("button");
  b.textContent = text;
  b.className = cls;
  b.addEventListener("click", onClick);
  return b;
}

async function act(action, g) {
  results.querySelectorAll("button").forEach((b) => (b.disabled = true)); // stop double clicks
  try {
    const response = await fetch(`/gate/${action}/${g.id}`, { method: "POST", headers: { "X-CSRF": GATE.csrf } });
    const data = await response.json();
    show(data.message, data.ok ? "success" : "error");
  } catch {
    show("Could not reach the server. Check the internet connection and try again.", "error");
  }
  await Promise.all([search(), refreshCounts()]);
}

async function resend(g) {
  const form = new FormData();
  form.append("csrf", GATE.csrf);
  const response = await fetch(`/admin/tickets/${g.id}/resend`, { method: "POST", body: form });
  show(response.ok ? `Link email sent again to ${g.name}. Check the Guests page if it does not arrive.` :
                     "Could not resend the link. Try from the Guests page.", response.ok ? "success" : "error");
}

function show(text, kind) {
  note.textContent = text;
  note.className = "flash " + kind;
  note.hidden = false;
}

async function refreshCounts() {
  try {
    const response = await fetch("/gate/counts");
    if (!response.ok) return;
    const c = await response.json();
    document.getElementById("checked-in").textContent = c.checked_in;
    document.getElementById("registered").textContent = c.registered;
    document.getElementById("not-registered").textContent = c.not_registered;
  } catch { /* offline for a moment; try again next time */ }
}

setInterval(refreshCounts, 10000); // keep the count live when other staff check people in
