// Type-ahead contact search on the admin "Send links" page.
const box = document.getElementById("search");
const results = document.getElementById("results");
const bulk = document.getElementById("bulk");
let timer;

if (box) {
  box.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(search, 250); // wait until typing pauses
  });
  results.addEventListener("change", () => {
    bulk.hidden = !results.querySelector("input:checked");
  });
  document.getElementById("send-form").addEventListener("submit", (e) => {
    const ticked = results.querySelectorAll("input:checked").length;
    if (e.submitter === bulk && !confirm(`Send registration links to ${ticked} guest(s)?`)) e.preventDefault();
  });
}

async function search() {
  const q = box.value.trim();
  bulk.hidden = true;
  if (q.length < 2) { setNote("Type at least 2 letters to search."); return; }
  const response = await fetch("/admin/contacts/search?q=" + encodeURIComponent(q));
  if (response.redirected && new URL(response.url).pathname === "/login") { location.assign(response.url); return; }
  if (!response.ok) { setNote("Search failed. Please refresh the page."); return; }
  const contacts = await response.json();
  if (box.value.trim() !== q) return; // a newer search is on its way
  if (!contacts.length) { setNote("No member found. Use \"Guest not in Members\" instead."); return; }
  results.replaceChildren(...contacts.map(resultRow));
}

function setNote(text) {
  const p = document.createElement("p");
  p.className = "muted";
  p.textContent = text;
  results.replaceChildren(p);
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

// Built with textContent (never innerHTML) so names can't inject HTML.
function resultRow(c) {
  const row = document.createElement("div");
  row.className = "result";
  const label = document.createElement("label");
  const avatar = document.createElement("span");
  avatar.className = "avatar soft";
  avatar.textContent = (c.name || c.email)[0].toUpperCase();
  const text = document.createElement("span");
  text.className = "result-text";
  const name = document.createElement("b");
  name.textContent = c.name || "(no name)";
  const details = document.createElement("small");
  details.textContent = c.email + (c.phone ? " · " + c.phone : "");
  text.append(name, details);

  if (c.ticket) {
    const badge = document.createElement("span");
    badge.className = "pill pill-link_sent";
    badge.textContent = c.ticket;
    label.append(avatar, text);
    row.append(label, badge);
  } else {
    const tick = document.createElement("input");
    tick.type = "checkbox";
    tick.name = "contact_id";
    tick.value = c.id;
    tick.setAttribute("aria-label", "Select " + (c.name || c.email));
    const send = document.createElement("button");
    send.name = "only";
    send.value = c.id;
    send.className = "btn btn-sm";
    send.append(icon("send"), "Send link");
    label.append(tick, avatar, text);
    row.append(label, send);
  }
  return row;
}
