// Personalised "I'll be attending" poster. Everything is drawn in the browser: the photo never leaves the device.

const canvas = document.getElementById("poster");
const ctx = canvas.getContext("2d");
const cropView = document.getElementById("poster-crop-view");
const photoInput = document.getElementById("poster-photo");
const nameInput = document.getElementById("poster-name");
const zoomInput = document.getElementById("poster-zoom");
const caption = document.getElementById("poster-caption");
const statusLine = document.getElementById("poster-status");
const buttons = document.querySelectorAll("[data-poster-action]:not([data-poster-action=copy])");

// Where things go, in pixels of the 1140 × 1600 poster (scaled if a bigger poster file is used).
const BASE_WIDTH = 1140;
const SPOT = { x: 895, y: 330, r: 168 };        // photo circle, over the photo at the top right
const BADGE_Y = SPOT.y + SPOT.r + 6;            // "I'LL BE ATTENDING" ribbon, over the bottom of the circle
const NAME_Y = BADGE_Y + 78, NAME_MAX_W = 440;  // name plate under the ribbon
const FONT = '"Plus Jakarta Sans", system-ui, sans-serif';
const GREEN = "#3f9a2b", GREEN_DEEP = "#0f2a1b", YELLOW = "#f6c21c";

const poster = new Image();
let photo = null, zoom = 1, pan = { x: 0, y: 0 };  // pan is in circle radii, so both canvases share it
let file = null, fileTimer;

function shareText() { return caption.value.trim(); }
function safeName() { return nameInput.value.trim().replace(/[^\w\- ]+/g, "").replace(/\s+/g, "-") || "guest"; }

// Draw the photo (or an empty-person placeholder) cropped to a circle.
function drawPhoto(c, x, y, r) {
  c.save();
  c.beginPath(); c.arc(x, y, r, 0, Math.PI * 2); c.clip();
  if (photo) {
    const s = Math.max(2 * r / photo.width, 2 * r / photo.height) * zoom;
    const w = photo.width * s, h = photo.height * s;
    c.drawImage(photo, x - w / 2 + pan.x * r, y - h / 2 + pan.y * r, w, h);
  } else {
    c.fillStyle = "#eef6ea"; c.fillRect(x - r, y - r, 2 * r, 2 * r);
    c.fillStyle = "#b9d3ad";
    c.beginPath(); c.arc(x, y - r * .18, r * .34, 0, Math.PI * 2); c.fill();
    c.beginPath(); c.ellipse(x, y + r * .78, r * .66, r * .5, 0, 0, Math.PI * 2); c.fill();
  }
  c.restore();
}

// Keep the photo covering the whole circle however it is moved or zoomed.
function clampPan() {
  if (!photo) return;
  const s = Math.max(2 / photo.width, 2 / photo.height) * zoom;
  const maxX = (photo.width * s - 2) / 2, maxY = (photo.height * s - 2) / 2;
  pan.x = Math.min(maxX, Math.max(-maxX, pan.x));
  pan.y = Math.min(maxY, Math.max(-maxY, pan.y));
}

function pill(text, cy, size, fill, color, padX, maxW) {
  ctx.font = `800 ${size}px ${FONT}`;
  while (ctx.measureText(text).width > maxW - padX * 2 && size > 18) ctx.font = `800 ${--size}px ${FONT}`;
  const w = ctx.measureText(text).width + padX * 2, h = size * 1.75;
  ctx.save();
  ctx.shadowColor = "rgba(0, 0, 0, .28)"; ctx.shadowBlur = 18; ctx.shadowOffsetY = 5;
  ctx.fillStyle = fill;
  ctx.beginPath(); ctx.roundRect(SPOT.x - w / 2, cy - h / 2, w, h, h / 2); ctx.fill();
  ctx.restore();
  ctx.fillStyle = color; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  ctx.fillText(text, SPOT.x, cy + size * .05);
}

function draw() {
  if (!poster.naturalWidth) return;
  canvas.width = poster.naturalWidth; canvas.height = poster.naturalHeight;
  ctx.drawImage(poster, 0, 0);
  const k = poster.naturalWidth / BASE_WIDTH;
  ctx.save(); ctx.scale(k, k);
  const { x, y, r } = SPOT;
  ctx.save();  // green ring with a soft shadow, then a white ring, then the photo
  ctx.shadowColor = "rgba(0, 0, 0, .35)"; ctx.shadowBlur = 30; ctx.shadowOffsetY = 8;
  ctx.fillStyle = GREEN; ctx.beginPath(); ctx.arc(x, y, r + 16, 0, Math.PI * 2); ctx.fill();
  ctx.restore();
  ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(x, y, r + 9, 0, Math.PI * 2); ctx.fill();
  drawPhoto(ctx, x, y, r);
  if ("letterSpacing" in ctx) ctx.letterSpacing = "2px";
  pill("I’LL BE ATTENDING", BADGE_Y, 25, YELLOW, GREEN_DEEP, 30, 400);
  if ("letterSpacing" in ctx) ctx.letterSpacing = "0px";
  pill(nameInput.value.trim() || "Your Name", NAME_Y, 40, "#fff", nameInput.value.trim() ? GREEN_DEEP : "#9aa89f", 34, NAME_MAX_W);
  ctx.restore();

  const cc = cropView.getContext("2d"), half = cropView.width / 2;
  cc.clearRect(0, 0, cropView.width, cropView.height);
  drawPhoto(cc, half, half, half);

  // Build the JPG ahead of time: phones only allow sharing straight after a tap, with no waiting in between.
  const ready = photo && nameInput.value.trim();
  file = null;
  buttons.forEach((b) => (b.disabled = true));
  document.getElementById("poster-ready").hidden = !!ready;
  clearTimeout(fileTimer);
  if (ready) fileTimer = setTimeout(() => canvas.toBlob((blob) => {
    file = new File([blob], `YPF-Annual-Dinner-${safeName()}.jpg`, { type: "image/jpeg" });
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
  const name = nameInput.value.trim();
  if (reported.has(name.toLowerCase())) return;
  reported.add(name.toLowerCase());
  const form = new FormData(); form.append("name", name);
  navigator.sendBeacon("/poster/made", form);
}

document.querySelectorAll("[data-poster-action]").forEach((b) =>
  b.addEventListener("click", () => {
    if (b.dataset.posterAction === "copy") return actions.copy();
    if (file) { actions[b.dataset.posterAction](); report(); }
  }));

photoInput.addEventListener("change", () => {
  const chosen = photoInput.files[0];
  if (!chosen) return;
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
    img.onerror = () => say("That photo could not be opened. Please choose a JPG or PNG picture.");
    img.src = reader.result;
  };
  reader.readAsDataURL(chosen);
});

nameInput.addEventListener("input", draw);
zoomInput.addEventListener("input", () => { zoom = +zoomInput.value; clampPan(); draw(); });

// Drag the small round preview to move the photo inside the circle.
let drag = null;
cropView.addEventListener("pointerdown", (e) => { if (photo) { drag = { x: e.clientX, y: e.clientY }; cropView.setPointerCapture(e.pointerId); } });
cropView.addEventListener("pointermove", (e) => {
  if (!drag) return;
  const r = cropView.clientWidth / 2;
  pan.x += (e.clientX - drag.x) / r; pan.y += (e.clientY - drag.y) / r;
  drag = { x: e.clientX, y: e.clientY };
  clampPan(); draw();
});
["pointerup", "pointercancel"].forEach((t) => cropView.addEventListener(t, () => (drag = null)));

if (navigator.canShare) document.querySelector(".share-native").hidden = false;
poster.onload = () => document.fonts.load(`800 40px ${FONT}`).finally(draw);
poster.src = canvas.dataset.poster;
