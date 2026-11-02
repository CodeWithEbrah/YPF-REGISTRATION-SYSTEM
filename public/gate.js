// Gate check-in page: search, check in, undo, and live counts.
const box = document.getElementById("gate-search");
const results = document.getElementById("gate-results");
const note = document.getElementById("gate-message");
const GATE = { csrf: results.dataset.csrf, isAdmin: Boolean(results.dataset.admin) };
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
  if (!guests.length) {
    const empty = document.createElement("p");
    empty.className = "card muted center";
    empty.textContent = "No guest found with that name.";
    results.replaceChildren(empty);
    return;
  }
  results.replaceChildren(...guests.map(guestRow));
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "/icons.svg#" + name);
  svg.append(use);
  return svg;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = text;
  return e;
}

const LABELS = { registered: "Registered", checked_in: "Checked in", link_sent: "Not registered" };

// Built with textContent (never innerHTML) so names can't inject HTML.
function guestRow(g) {
  const row = el("div", "guest " + g.status);
  const who = el("div", "guest-who");
  const avatar = el("span", "avatar soft lg", g.name[0].toUpperCase());
  const text = el("div");
  text.append(el("strong", "", g.name));
  const meta = el("div", "guest-meta");
  meta.append(el("span", "pill pill-" + g.status, LABELS[g.status]));
  if (g.phone_end) meta.append(el("span", "muted", "Phone ending " + g.phone_end));
  if (g.checked_in) meta.append(el("span", "muted", g.checked_in));
  text.append(meta);
  who.append(avatar, text);

  const actions = el("div", "actions");
  if (g.status === "registered") {
    actions.append(button("Check in", "btn btn-primary btn-xl", "check", () => act("checkin", g)));
  } else if (g.status === "checked_in") {
    actions.append(button("Undo", "btn btn-lg", "undo", () => {
      if (confirm(`Undo the check-in for ${g.name}?`)) act("undo", g);
    }));
  } else {
    if (GATE.isAdmin) {
      const register = el("a", "btn btn-primary btn-lg");
      register.href = "/gate/register?ticket=" + g.id;
      register.append(icon("user-plus"), "Register now");
      actions.append(register);
    } else {
      actions.append(el("span", "pill pill-error", "Ask an admin to register them"));
    }
    if (g.has_email) actions.append(button("Resend link", "btn btn-lg", "mail", () => resend(g)));
  }
  row.append(who, actions);
  return row;
}

function button(text, cls, iconName, onClick) {
  const b = el("button", cls);
  b.append(icon(iconName), text);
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
  show(response.ok ? `Link email sent again to ${g.name}. Check the Guest list if it does not arrive.` :
                     "Could not resend the link. Try from the Guest list page.", response.ok ? "success" : "error");
}

function show(text, kind) {
  note.replaceChildren(icon(kind === "success" ? "check-circle" : "alert"), el("span", "", text));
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
    document.getElementById("progress-bar").style.width = (c.registered ? Math.round(100 * c.checked_in / c.registered) : 0) + "%";
  } catch { /* offline for a moment; try again next time */ }
}

setInterval(refreshCounts, 10000); // keep the count live when other staff check people in
