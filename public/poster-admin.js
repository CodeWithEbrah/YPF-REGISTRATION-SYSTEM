// Admin poster editor: upload the event's poster, then place the photo circle, the "I'LL BE ATTENDING" ribbon and the
// name plate. Each part can be dragged and resized on its own; the first placement is found automatically.

const form = document.getElementById("poster-form");
const canvas = document.getElementById("poster-edit");
const ctx = canvas.getContext("2d");
const fileInput = document.getElementById("poster-file");
const sizeInput = document.getElementById("poster-size");
const sizeLabel = document.getElementById("poster-size-label");
const errorLine = document.getElementById("poster-error");
const spot = { x: +form.elements.x.value, y: +form.elements.y.value, r: +form.elements.r.value };
let layout = JSON.parse(form.elements.layout.value || "null");  // null until the poster is loaded
const MAX_WIDTH = 2000;            // sharp on any phone, and small enough to upload (the server takes up to 4 MB)
const MAX_UPLOAD = 3.8 * 1024 * 1024;
// Size slider range per part: photo radius, or text height, as fractions of the poster width.
const PARTS = {
  photo: { label: "Photo size", min: .04, max: .25 },
  badge: { label: "“I’ll be attending” size", min: .008, max: .06 },
  name: { label: "Name size", min: .012, max: .09 },
};
let poster = null, preparing = false, selected = "photo", boxes = null;

function showError(text) { errorLine.textContent = text; errorLine.hidden = !text; }

const part = (name) => (name === "photo" ? spot : layout[name]);
const sizeOf = (name) => (name === "photo" ? spot.r : layout[name].size);

function draw() {
  const [W, H] = PosterDraw.sizeOf(poster);
  layout ??= PosterDraw.textLayout(spot, W, H);
  boxes = PosterDraw.draw(ctx, poster, spot, { layout });
  // Dashed outline round the selected part (only in this editor; guests never see it).
  const b = boxes[selected], pad = W * .008;
  ctx.save();
  ctx.lineWidth = Math.max(2, W / 400);
  ctx.setLineDash([W / 90, W / 140]);
  for (const [color, offset] of [["#fff", 0], ["#0f2a1b", W / 140]]) {
    ctx.strokeStyle = color; ctx.lineDashOffset = offset;
    ctx.beginPath();
    if (selected === "photo") ctx.arc(b.x, b.y, b.r + pad, 0, Math.PI * 2);
    else ctx.roundRect(b.x - pad, b.y - pad, b.w + pad * 2, b.h + pad * 2, (b.h + pad * 2) / 2);
    ctx.stroke();
  }
  ctx.restore();
  form.elements.x.value = spot.x.toFixed(4); form.elements.y.value = spot.y.toFixed(4); form.elements.r.value = spot.r.toFixed(4);
  form.elements.layout.value = JSON.stringify(layout);
}

function select(name) {
  selected = name;
  draw();  // first: it fills in the text layout if it was reset
  document.querySelectorAll("[data-part]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.part === name));
  Object.assign(sizeInput, { min: PARTS[name].min, max: PARTS[name].max });
  sizeInput.value = sizeOf(name);
  sizeLabel.textContent = PARTS[name].label;
}

function placeAutomatically() {
  Object.assign(spot, PosterDraw.findSpot(poster));
  layout = null;  // text goes back under the photo
  select(selected);
}

function show(source) {
  poster = source;
  canvas.hidden = false;
  document.getElementById("poster-empty").hidden = true;
  document.getElementById("poster-controls").hidden = false;
}

const fontReady = document.fonts.load('800 40px "Plus Jakarta Sans"').catch(() => {});

if (canvas.dataset.poster) {
  const img = new Image();
  img.onload = () => fontReady.then(() => { show(img); select("photo"); });
  img.src = canvas.dataset.poster;
}

// A new poster is redrawn into a clean JPG before upload: smaller, and nothing but pixels reaches the server.
fileInput.addEventListener("change", () => {
  const chosen = fileInput.files[0];
  showError("");
  if (!chosen) return;
  if (!["image/jpeg", "image/png", "image/webp"].includes(chosen.type)) {
    fileInput.value = ""; return showError("Please choose the poster as a JPG or PNG picture.");
  }
  preparing = true;
  const reader = new FileReader();
  reader.onload = () => {
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, MAX_WIDTH / img.naturalWidth);
      const clean = document.createElement("canvas");
      clean.width = Math.round(img.naturalWidth * scale); clean.height = Math.round(img.naturalHeight * scale);
      const c = clean.getContext("2d");
      c.fillStyle = "#fff"; c.fillRect(0, 0, clean.width, clean.height);  // transparent PNG areas become white, not black
      c.drawImage(img, 0, 0, clean.width, clean.height);
      const encode = (quality) => clean.toBlob((blob) => {
        if (blob.size > MAX_UPLOAD && quality > .6) return encode(quality - .1);
        try {
          const dt = new DataTransfer();
          dt.items.add(new File([blob], "poster.jpg", { type: "image/jpeg" }));
          fileInput.files = dt.files;
        } catch { /* very old browser: the original file is sent and checked by the server */ }
        preparing = false;
      }, "image/jpeg", quality);
      encode(.9);
      fontReady.then(() => { show(clean); placeAutomatically(); });
    };
    img.onerror = () => { preparing = false; fileInput.value = ""; showError("That picture could not be opened. Please choose a JPG or PNG."); };
    img.src = reader.result;
  };
  reader.readAsDataURL(chosen);
});

form.addEventListener("submit", (e) => { if (preparing) { e.preventDefault(); showError("Still preparing the poster – try again in a second."); } });

sizeInput.addEventListener("input", () => {
  if (selected === "photo") spot.r = +sizeInput.value; else layout[selected].size = +sizeInput.value;
  draw();
});
document.querySelectorAll("[data-part]").forEach((b) => b.addEventListener("click", () => select(b.dataset.part)));
document.getElementById("poster-auto").addEventListener("click", placeAutomatically);
document.getElementById("poster-lineup").addEventListener("click", () => { layout = null; select(selected); });

// Which part is under the pointer (top-most first: name, ribbon, photo).
function hit(px, py) {
  for (const name of ["name", "badge"]) {
    const b = boxes[name];
    if (px >= b.x && px <= b.x + b.w && py >= b.y && py <= b.y + b.h) return name;
  }
  return Math.hypot(px - boxes.photo.x, py - boxes.photo.y) <= boxes.photo.r ? "photo" : null;
}

const clamp = (v) => Math.min(1, Math.max(0, v));
let drag = null;
canvas.addEventListener("pointerdown", (e) => {
  if (!poster) return;
  const box = canvas.getBoundingClientRect();
  const name = hit((e.clientX - box.left) * canvas.width / box.width, (e.clientY - box.top) * canvas.height / box.height);
  if (!name) return;
  if (name !== selected) select(name);
  const p = part(name);
  drag = { x: e.clientX, y: e.clientY, sx: p.x, sy: p.y };
  canvas.setPointerCapture(e.pointerId);
});
canvas.addEventListener("pointermove", (e) => {
  if (!drag) return;
  const box = canvas.getBoundingClientRect(), p = part(selected);
  p.x = clamp(drag.sx + (e.clientX - drag.x) / box.width);
  p.y = clamp(drag.sy + (e.clientY - drag.y) / box.height);
  draw();
});
["pointerup", "pointercancel"].forEach((t) => canvas.addEventListener(t, () => (drag = null)));

// Arrow keys nudge the selected part (hold Shift for bigger steps).
canvas.addEventListener("keydown", (e) => {
  const step = e.shiftKey ? .01 : .002, moves = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
  if (!poster || !moves[e.key]) return;
  e.preventDefault();
  const p = part(selected);
  p.x = clamp(p.x + moves[e.key][0] * step); p.y = clamp(p.y + moves[e.key][1] * step);
  draw();
});
