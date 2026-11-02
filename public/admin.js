// Type-ahead contact search on the admin Guests page.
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
  if (q.length < 2) { results.replaceChildren(); return; }
  const response = await fetch("/admin/contacts/search?q=" + encodeURIComponent(q));
  if (!response.ok) { results.textContent = "Search failed. Please refresh the page."; return; }
  const contacts = await response.json();
  if (box.value.trim() !== q) return; // a newer search is on its way
  if (!contacts.length) {
    results.textContent = "No contacts found. Use \"Guest not in the contacts?\" below.";
    return;
  }
  results.replaceChildren(...contacts.map(resultRow));
}

// Built with textContent (never innerHTML) so names can't inject HTML.
function resultRow(c) {
  const row = document.createElement("div");
  row.className = "result";
  const label = document.createElement("label");
  const details = document.createElement("span");
  details.textContent = `${c.name || "(no name)"} · ${c.email}${c.phone ? " · " + c.phone : ""}`;
  if (c.ticket) {
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = c.ticket;
    label.append(details, badge);
    row.append(label);
  } else {
    const tick = document.createElement("input");
    tick.type = "checkbox";
    tick.name = "contact_id";
    tick.value = c.id;
    const send = document.createElement("button");
    send.name = "only";
    send.value = c.id;
    send.className = "small";
    send.textContent = "Send link";
    label.append(tick, details);
    row.append(label, send);
  }
  return row;
}
