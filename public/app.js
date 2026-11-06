// Small behaviours used on every page. Kept in a file (not inline) so the strict
// Content-Security-Policy can block any script that isn't ours.

// Open/close the side menu on phones.
document.querySelectorAll("[data-nav-toggle]").forEach((el) =>
  el.addEventListener("click", () => document.body.classList.toggle("nav-open"))
);

// A "Show password" tick box reveals every password field in its form.
document.querySelectorAll("[data-show-password]").forEach((box) =>
  box.addEventListener("change", () =>
    box.form.querySelectorAll('[autocomplete$="password"]').forEach((input) => (input.type = box.checked ? "text" : "password")))
);

// Forms marked data-once disable their buttons after the first press, so a double tap can't submit twice.
// Done a moment later: a button disabled straight away would drop its name/value (e.g. action=create) from the form.
document.querySelectorAll("form[data-once]").forEach((form) =>
  form.addEventListener("submit", () =>
    setTimeout(() => form.querySelectorAll("button").forEach((b) => (b.disabled = true)), 0))
);

// Search boxes marked data-live-search update the results while typing (the page itself still works without it).
document.querySelectorAll("form[data-live-search]").forEach((form) => {
  const id = form.dataset.liveSearch;
  let timer, latest = 0;
  form.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const url = form.action + "?" + new URLSearchParams(new FormData(form));
      const mine = ++latest;
      try {
        const response = await fetch(url);
        if (response.redirected && new URL(response.url).pathname === "/login") { location.assign(response.url); return; }
        const html = await response.text();
        if (mine !== latest) return; // a newer search has started
        const fresh = new DOMParser().parseFromString(html, "text/html").getElementById(id);
        // Look the results area up each time: the previous one has been replaced by an earlier search.
        if (fresh) { document.getElementById(id).replaceWith(fresh); history.replaceState(null, "", url); bindRows(fresh); }
      } catch { /* offline for a moment: the Search button still works */ }
    }, 250);
  });
});

// Table rows marked data-href open that page when clicked anywhere on the row.
function bindRows(root) {
  root.querySelectorAll("tr[data-href]").forEach((row) =>
    row.addEventListener("click", (e) => { if (!e.target.closest("a, button")) location.href = row.dataset.href; })
  );
}
bindRows(document);

// Buttons marked data-print open the print dialog.
document.querySelectorAll("[data-print]").forEach((el) => el.addEventListener("click", () => window.print()));

// Links marked data-back return to the previous page of this site (the link's own address is the fallback).
document.querySelectorAll("[data-back]").forEach((el) => el.addEventListener("click", (e) => {
  if (document.referrer.startsWith(location.origin) && history.length > 1) {
    e.preventDefault();
    history.back();
  }
}));

// Auto-logout after 30 minutes without clicks, typing or scrolling (the server enforces the same limit).
if (document.body.classList.contains("app")) {
  const IDLE_MS = 30 * 60 * 1000, PING_MS = 5 * 60 * 1000;
  let idleTimer, lastPing = Date.now();
  const restart = () => {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => location.assign("/admin/"), IDLE_MS + 5000); // the server then shows the login page
    if (Date.now() - lastPing > PING_MS) { lastPing = Date.now(); fetch("/account/ping").catch(() => {}); }
  };
  ["click", "keydown", "input", "scroll", "touchstart"].forEach((type) =>
    addEventListener(type, restart, { passive: true, capture: true }));
  restart();
}

// Buttons marked data-copy="text" copy that text and say so for a moment.
document.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", () =>
  navigator.clipboard?.writeText(b.dataset.copy).then(() => {
    const label = b.lastChild.textContent;
    b.lastChild.textContent = "Copied!";
    setTimeout(() => (b.lastChild.textContent = label), 1500);
  })));

// Forms marked data-refresh-after-submit open their result in a new tab; this page then reloads to show the change.
document.querySelectorAll("form[data-refresh-after-submit]").forEach((form) =>
  form.addEventListener("submit", () => setTimeout(() => location.reload(), 1500)));

// Buttons marked data-confirm ask before submitting.
document.querySelectorAll("[data-confirm]").forEach((el) =>
  el.addEventListener("click", (e) => { if (!confirm(el.dataset.confirm)) e.preventDefault(); })
);
