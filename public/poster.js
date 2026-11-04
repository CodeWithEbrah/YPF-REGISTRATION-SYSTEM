// Personalised "I'll be attending" poster. Everything is drawn in the browser: the photo never leaves the device.

const canvas = document.getElementById("poster");
const ctx = canvas.getContext("2d");
const cropView = document.getElementById("poster-crop-view");
const photoInput = document.getElementById("poster-photo");
const nameInput = document.getElementById("poster-name");
const nameError = document.getElementById("poster-name-error");
const zoomInput = document.getElementById("poster-zoom");
const caption = document.getElementById("poster-caption");
const statusLine = document.getElementById("poster-status");
const buttons = document.querySelectorAll("[data-poster-action]:not([data-poster-action=copy])");
const spot = { x: +canvas.dataset.x, y: +canvas.dataset.y, r: +canvas.dataset.r };
const layout = JSON.parse(canvas.dataset.layout || "null");  // where the admin put the ribbon and name

// Same rule as the server (helpers.POSTER_NAME_RE): words of letters (apostrophes allowed) joined by space or hyphen;
// a full stop only after a word, so links like "evil.com" are refused.
const NAME_RE = /^\p{L}[\p{L}'’‘ʼ]*\.?(?:[ -]\p{L}[\p{L}'’‘ʼ]*\.?)*$/u;
const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"];
const MAX_PHOTO_MB = 20;

const poster = new Image();
let photo = null, zoom = 1, pan = { x: 0, y: 0 };
let file = null, fileTimer;

function shareText() { return caption.value.trim(); }
function cleanName() {
  const name = nameInput.value.normalize("NFC").trim().replace(/\s+/g, " ");
  return name && name.length <= 32 && NAME_RE.test(name) ? name : null;
}

function draw() {
  if (!poster.naturalWidth) return;
  const name = cleanName();
  const typed = nameInput.value.trim();
  nameError.hidden = !typed || !!name;
  PosterDraw.draw(ctx, poster, spot, { photo, zoom, pan, name: name || "", layout });

  const cc = cropView.getContext("2d"), half = cropView.width / 2;
  cc.clearRect(0, 0, cropView.width, cropView.height);
  PosterDraw.drawPhoto(cc, half, half, half, photo, zoom, pan);

  // Build the JPG ahead of time: phones only allow sharing straight after a tap, with no waiting in between.
  const ready = photo && name;
  file = null;
  buttons.forEach((b) => (b.disabled = true));
  document.getElementById("poster-ready").hidden = !!ready;
  clearTimeout(fileTimer);
  if (ready) fileTimer = setTimeout(() => canvas.toBlob((blob) => {
    const fileName = `${canvas.dataset.file}-${name}`.replace(/[^\p{L}\p{N}]+/gu, "-");
    file = new File([blob], `${fileName}.jpg`, { type: "image/jpeg" });
    buttons.forEach((b) => (b.disabled = false));
  }, "image/jpeg", .92), 250);
}

function say(text) { statusLine.textContent = text; }

function copyCaption() {
  return navigator.clipboard?.writeText(shareText()).then(() => true, () => false) ?? Promise.resolve(false);
}

function save(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name;
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

const canShareFile = () => file && navigator.canShare?.({ files: [file] });

async function nativeShare() {
  copyCaption();  // some apps (WhatsApp, Instagram) drop the text when an image is shared
  try {
    await navigator.share({ files: [file], text: shareText() });
    say("Shared! Your caption is also copied in case the app left it out.");
  } catch (e) {
    if (e.name !== "AbortError") { save(file, file.name); say("Sharing is not available here, so your poster was downloaded instead."); }
  }
}

// Social sites can't take an image through a link: download the poster, copy the caption, open the site to post it.
function openSite(url, site) {
  window.open(url, "_blank", "noopener");
  save(file, file.name);
  copyCaption().then((ok) => say(`Your poster was downloaded${ok ? " and the caption copied" : ""}. Attach it to your ${site} post.`));
}

const pageUrl = encodeURIComponent(location.origin + location.pathname);
const actions = {
  jpg: () => { save(file, file.name); copyCaption().then((ok) => say(ok ? "Downloaded! The caption is copied – paste it when you post." : "Downloaded!")); },
  png: () => canvas.toBlob((blob) => {
    save(blob, file.name.replace(/\.jpg$/, ".png"));
    copyCaption().then((ok) => say(ok ? "Downloaded! The caption is copied – paste it when you post." : "Downloaded!"));
  }, "image/png"),
  share: nativeShare,
  whatsapp: () => canShareFile() ? nativeShare()
    : openSite(`https://wa.me/?text=${encodeURIComponent(shareText())}`, "WhatsApp"),
  facebook: () => openSite(`https://www.facebook.com/sharer/sharer.php?u=${pageUrl}`, "Facebook"),
  x: () => openSite(`https://x.com/intent/post?text=${encodeURIComponent(shareText())}`, "X"),
  linkedin: () => openSite(`https://www.linkedin.com/sharing/share-offsite/?url=${pageUrl}`, "LinkedIn"),
  copy: () => copyCaption().then((ok) => say(ok ? "Caption copied." : "Could not copy – select the caption and copy it yourself.")),
};

// Tell YPF the name on each poster that gets downloaded or shared (once per name). The photo is never sent.
const reported = new Set();
function report() {
  const name = cleanName();
  if (!name || reported.has(name.toLowerCase())) return;
  reported.add(name.toLowerCase());
  const form = new FormData(); form.append("name", name);
  navigator.sendBeacon(canvas.dataset.made, form);
}

document.querySelectorAll("[data-poster-action]").forEach((b) =>
  b.addEventListener("click", () => {
    if (b.dataset.posterAction === "copy") return actions.copy();
    if (file) { actions[b.dataset.posterAction](); report(); }
  }));

photoInput.addEventListener("change", () => {
  const chosen = photoInput.files[0];
  if (!chosen) return;
  // Only ordinary photos: no SVG or other files that can carry code. The photo is only ever drawn as pixels.
  if (!PHOTO_TYPES.includes(chosen.type)) { photoInput.value = ""; return say("Please choose a photo (JPG, PNG or WebP)."); }
  if (chosen.size > MAX_PHOTO_MB * 1024 * 1024) { photoInput.value = ""; return say(`That photo is too big. Please choose one under ${MAX_PHOTO_MB} MB.`); }
  // Read as a data: address – the page's security rules allow those for images.
  const reader = new FileReader();
  reader.onload = () => {
    const img = new Image();
    img.onload = () => {
      photo = img; zoom = 1; pan = { x: 0, y: 0 }; zoomInput.value = 1;
      document.getElementById("poster-crop").hidden = false;
      document.getElementById("poster-photo-label").textContent = "Change photo";
      say("");
      draw();
    };
    img.onerror = () => { photoInput.value = ""; say("That photo could not be opened. Please choose a JPG or PNG picture."); };
    img.src = reader.result;
  };
  reader.readAsDataURL(chosen);
});

nameInput.addEventListener("input", draw);
zoomInput.addEventListener("input", () => { zoom = +zoomInput.value; if (photo) PosterDraw.clampPan(photo, zoom, pan); draw(); });

// Drag the small round preview to move the photo inside the circle.
let drag = null;
cropView.addEventListener("pointerdown", (e) => { if (photo) { drag = { x: e.clientX, y: e.clientY }; cropView.setPointerCapture(e.pointerId); } });
cropView.addEventListener("pointermove", (e) => {
  if (!drag) return;
  const r = cropView.clientWidth / 2;
  pan.x += (e.clientX - drag.x) / r; pan.y += (e.clientY - drag.y) / r;
  drag = { x: e.clientX, y: e.clientY };
  PosterDraw.clampPan(photo, zoom, pan); draw();
});
["pointerup", "pointercancel"].forEach((t) => cropView.addEventListener(t, () => (drag = null)));

if (navigator.canShare) document.querySelector(".share-native").hidden = false;
poster.onload = () => document.fonts.load('800 40px "Plus Jakarta Sans"').finally(draw);
poster.src = canvas.dataset.poster;
