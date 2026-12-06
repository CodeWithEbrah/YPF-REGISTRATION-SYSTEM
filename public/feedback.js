// Feedback form: once name and email are typed, ask whether this person already sent the form.
// If so, fill in their earlier answers so they change them instead of sending a second response.
const form = document.getElementById("fb-form");
const notice = document.getElementById("fb-notice");
const label = document.querySelector("#fb-submit span");
const KEEP = new Set(["name", "email", "website", "editing"]);
let asked = "";

function fill(answers) {
  for (const el of form.elements) {
    if (!el.name || KEEP.has(el.name)) continue;
    const value = answers[el.name];
    if (el.type === "radio") el.checked = value === el.value;
    else if (el.type === "checkbox") el.checked = Array.isArray(value) && value.includes(el.value);
    else if (el.tagName === "TEXTAREA" || el.type === "text") el.value = value || "";
  }
}

function show(text, editing) {
  notice.hidden = !text;
  notice.classList.toggle("success", editing);
  notice.classList.toggle("warning", !editing);
  notice.querySelector("span").textContent = text;
  label.textContent = editing ? "Save changes" : "Send feedback";
  form.elements.editing.value = editing ? "1" : "";
}

async function check() {
  const name = form.elements.name.value.trim(), email = form.elements.email.value.trim();
  const key = name.toLowerCase() + "|" + email.toLowerCase();
  if (name.length < 2 || !email.includes("@") || key === asked) return;
  asked = key;
  try {
    const r = await (await fetch(form.dataset.find + "?" + new URLSearchParams({ name, email }))).json();
    if (r.status === "found") {
      fill(r.answers);
      show(`You already sent your feedback on ${r.saved}. Your answers are filled in below: change anything you like and press Save changes.`, true);
    } else if (r.status === "name_mismatch") {
      show("Feedback from this email has already been sent under another name. Enter the same full name you used before to see and change your answers.", false);
    } else if (form.elements.editing.value) {
      show("", false);  // they changed to an email with no earlier answers: back to a new response
    }
  } catch { asked = ""; }  // offline for a moment: try again on the next change
}

form.elements.name.addEventListener("change", check);
form.elements.email.addEventListener("change", check);
