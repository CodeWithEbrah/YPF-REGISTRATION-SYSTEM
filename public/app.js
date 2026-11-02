// Small behaviours used on every page. Kept in a file (not inline) so the strict
// Content-Security-Policy can block any script that isn't ours.

// Open/close the side menu on phones.
document.querySelectorAll("[data-nav-toggle]").forEach((el) =>
  el.addEventListener("click", () => document.body.classList.toggle("nav-open"))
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
        const html = await (await fetch(url)).text();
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

// Buttons marked data-confirm ask before submitting.
document.querySelectorAll("[data-confirm]").forEach((el) =>
  el.addEventListener("click", (e) => { if (!confirm(el.dataset.confirm)) e.preventDefault(); })
);
