// Admin poster editor: upload the event's poster, place the photo circle (found automatically, movable by hand), save.

const form = document.getElementById("poster-form");
const canvas = document.getElementById("poster-edit");
const ctx = canvas.getContext("2d");
const fileInput = document.getElementById("poster-file");
const sizeInput = document.getElementById("poster-size");
const errorLine = document.getElementById("poster-error");
const spot = { x: +form.elements.x.value, y: +form.elements.y.value, r: +form.elements.r.value };
const MAX_WIDTH = 2000;            // sharp on any phone, and small enough to upload (the server takes up to 4 MB)
const MAX_UPLOAD = 3.8 * 1024 * 1024;
let poster = null, preparing = false;

function showError(text) { errorLine.textContent = text; errorLine.hidden = !text; }

function draw() {
  const [W, H] = PosterDraw.sizeOf(poster);
  PosterDraw.clampSpot(spot, W, H);
  PosterDraw.draw(ctx, poster, spot);
  for (const k of ["x", "y", "r"]) form.elements[k].value = spot[k].toFixed(4);
  sizeInput.value = spot.r;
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
  img.onload = () => fontReady.then(() => { show(img); draw(); });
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
      fontReady.then(() => { show(clean); Object.assign(spot, PosterDraw.findSpot(clean)); draw(); });
    };
    img.onerror = () => { preparing = false; fileInput.value = ""; showError("That picture could not be opened. Please choose a JPG or PNG."); };
    img.src = reader.result;
  };
  reader.readAsDataURL(chosen);
});

form.addEventListener("submit", (e) => { if (preparing) { e.preventDefault(); showError("Still preparing the poster – try again in a second."); } });

sizeInput.addEventListener("input", () => { spot.r = +sizeInput.value; draw(); });
document.getElementById("poster-auto").addEventListener("click", () => { Object.assign(spot, PosterDraw.findSpot(poster)); draw(); });

// Drag anywhere on the poster to move the circle (it follows the pointer from where it was).
let drag = null;
canvas.addEventListener("pointerdown", (e) => {
  if (!poster) return;
  drag = { x: e.clientX, y: e.clientY, sx: spot.x, sy: spot.y };
  canvas.setPointerCapture(e.pointerId);
});
canvas.addEventListener("pointermove", (e) => {
  if (!drag) return;
  const box = canvas.getBoundingClientRect();
  spot.x = drag.sx + (e.clientX - drag.x) / box.width;
  spot.y = drag.sy + (e.clientY - drag.y) / box.height;
  draw();
});
["pointerup", "pointercancel"].forEach((t) => canvas.addEventListener(t, () => (drag = null)));

document.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", () =>
  navigator.clipboard?.writeText(b.dataset.copy).then(() => {
    const label = b.lastChild.textContent;
    b.lastChild.textContent = "Copied!";
    setTimeout(() => (b.lastChild.textContent = label), 1500);
  })));
