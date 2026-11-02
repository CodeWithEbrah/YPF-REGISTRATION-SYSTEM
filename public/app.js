// Small behaviours used on every page. Kept in a file (not inline) so the strict
// Content-Security-Policy can block any script that isn't ours.

// Open/close the side menu on phones.
document.querySelectorAll("[data-nav-toggle]").forEach((el) =>
  el.addEventListener("click", () => document.body.classList.toggle("nav-open"))
);

// Forms marked data-once disable their button after the first press, so a double tap can't submit twice.
document.querySelectorAll("form[data-once]").forEach((form) =>
  form.addEventListener("submit", () => form.querySelectorAll("button").forEach((b) => (b.disabled = true)))
);

// Buttons marked data-print open the print dialog.
document.querySelectorAll("[data-print]").forEach((el) => el.addEventListener("click", () => window.print()));

// Table rows marked data-href open that page when clicked anywhere on the row.
document.querySelectorAll("tr[data-href]").forEach((row) =>
  row.addEventListener("click", (e) => { if (!e.target.closest("a, button")) location.href = row.dataset.href; })
);

// Buttons marked data-confirm ask before submitting.
document.querySelectorAll("[data-confirm]").forEach((el) =>
  el.addEventListener("click", (e) => { if (!confirm(el.dataset.confirm)) e.preventDefault(); })
);
