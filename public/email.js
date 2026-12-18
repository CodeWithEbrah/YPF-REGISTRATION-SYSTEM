// Bulk email page: fill in a ready-made message, and ask before sending.
const form = document.getElementById("email-form");
const templates = JSON.parse(document.getElementById("email-templates").textContent);
const pick = document.getElementById("template-pick");
const FIELDS = ["look", "signoff", "subject", "preview_text", "eyebrow", "heading", "body", "button_text", "button_link"];

pick.addEventListener("change", () => {
  const t = templates.find((x) => x.key === pick.value);
  if (!t) return;
  const typed = form.elements.body.value.trim() && !templates.some((x) => x.body.trim() === form.elements.body.value.trim());
  if (typed && !confirm("Replace what you have typed with this message?")) { pick.value = ""; return; }
  for (const name of FIELDS) form.elements[name].value = t[name];
  form.elements.body.focus();
});

// Send now or schedule: show the date box only when scheduling.
const sendAt = document.getElementById("send-at");
function showWhen() {
  const later = form.elements.when.value === "later";
  document.getElementById("send-at-box").hidden = !later;
  document.getElementById("send-label").textContent = later ? "Schedule" : "Send now";
  if (later && !sendAt.min) {
    const soon = new Date(Date.now() + 10 * 60000 - new Date().getTimezoneOffset() * 60000);
    sendAt.min = soon.toISOString().slice(0, 16);
  }
}
form.querySelectorAll("input[name=when]").forEach((r) => r.addEventListener("change", showWhen));
showWhen();

form.addEventListener("submit", (e) => {
  const action = e.submitter && e.submitter.value;
  if (action === "send") {
    const list = document.getElementById("list-pick").selectedOptions[0];
    const extra = form.elements.extra_emails.value.split(/[\s,;]+/).filter(Boolean).length;
    const to = [];
    if (list.value) to.push(`the list "${list.textContent.trim()}"`);
    if (extra) to.push(`${extra} other address${extra === 1 ? "" : "es"}`);
    const later = form.elements.when.value === "later" && sendAt.value;
    const when = later
      ? "on " + new Date(sendAt.value).toLocaleString("en-GB", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })
      : "now";
    const verb = later ? "Schedule" : "Send";
    if (to.length && !confirm(`${verb} "${form.elements.subject.value}" ${when} to ${to.join(" and ")}?`)) {
      e.preventDefault();
      return;
    }
  }
  if (action !== "preview") {
    // Stop a double click from sending twice. The clicked button's value is sent before it is disabled.
    setTimeout(() => form.querySelectorAll("button").forEach((b) => { b.disabled = true; }), 0);
  }
});
