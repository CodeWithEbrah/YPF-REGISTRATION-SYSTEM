// Draws the "I'll be attending" overlay. Shared by the guest page (poster.js) and the admin editor (poster-admin.js).
// A spot is { x, y, r }: the photo circle's centre as fractions of the poster's width and height, and its radius
// as a fraction of the width. The rings, ribbon and name plate are all sized from the radius.
const PosterDraw = (() => {
  const FONT = '"Plus Jakarta Sans", system-ui, sans-serif';
  const GREEN = "#3f9a2b", GREEN_DEEP = "#0f2a1b", YELLOW = "#f6c21c";
  // Space the whole overlay takes around the circle centre, in radii (the name plate is the widest and lowest part).
  const BOX = { half: 1.42, top: 1.12, bottom: 1.78 };

  const sizeOf = (img) => [img.naturalWidth || img.width, img.naturalHeight || img.height];

  // The photo (or an empty-person placeholder) cropped to a circle. pan is in radii.
  function drawPhoto(c, x, y, r, photo, zoom = 1, pan = { x: 0, y: 0 }) {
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
  function clampPan(photo, zoom, pan) {
    const s = Math.max(2 / photo.width, 2 / photo.height) * zoom;
    const maxX = (photo.width * s - 2) / 2, maxY = (photo.height * s - 2) / 2;
    pan.x = Math.min(maxX, Math.max(-maxX, pan.x));
    pan.y = Math.min(maxY, Math.max(-maxY, pan.y));
  }

  function pill(c, text, cx, cy, size, fill, color, padX, maxW) {
    c.font = `800 ${size}px ${FONT}`;
    while (c.measureText(text).width > maxW - padX * 2 && size > 6) c.font = `800 ${--size}px ${FONT}`;
    const w = c.measureText(text).width + padX * 2, h = size * 1.75;
    c.save();
    c.shadowColor = "rgba(0, 0, 0, .28)"; c.shadowBlur = h / 4; c.shadowOffsetY = h / 14;
    c.fillStyle = fill;
    c.beginPath(); c.roundRect(cx - w / 2, cy - h / 2, w, h, h / 2); c.fill();
    c.restore();
    c.fillStyle = color; c.textAlign = "center"; c.textBaseline = "middle";
    c.fillText(text, cx, cy + size * .05);
    return { x: cx - w / 2, y: cy - h / 2, w, h };
  }

  // Where the ribbon and name sit when the admin hasn't moved them: centred under the photo.
  // Each is { x, y, size }: centre as fractions of the poster's width and height, font size as a fraction of the width.
  function textLayout(spot, W, H) {
    const s = spot.r * W / 168, badgeY = spot.y * H + spot.r * W + 6 * s;
    return {
      badge: { x: spot.x, y: badgeY / H, size: 27 * s / W },
      name: { x: spot.x, y: (badgeY + 82 * s) / H, size: 46 * s / W },
    };
  }

  // Poster at full size with the overlay. name "" shows a grey "Your Name" placeholder. layout null = textLayout.
  // Returns where each part was drawn (in poster pixels), so the admin editor can tell what was clicked.
  function draw(c, poster, spot, { photo = null, zoom = 1, pan, name = "", layout = null } = {}) {
    const [W, H] = sizeOf(poster);
    c.canvas.width = W; c.canvas.height = H;
    c.drawImage(poster, 0, 0, W, H);
    const L = layout || textLayout(spot, W, H);
    const r = spot.r * W, x = spot.x * W, y = spot.y * H, s = r / 168;  // s: 1 = the size first designed
    c.save();  // green ring with a soft shadow, then a white ring, then the photo
    c.shadowColor = "rgba(0, 0, 0, .35)"; c.shadowBlur = 30 * s; c.shadowOffsetY = 8 * s;
    c.fillStyle = GREEN; c.beginPath(); c.arc(x, y, r + 16 * s, 0, Math.PI * 2); c.fill();
    c.restore();
    c.fillStyle = "#fff"; c.beginPath(); c.arc(x, y, r + 9 * s, 0, Math.PI * 2); c.fill();
    drawPhoto(c, x, y, r, photo, zoom, pan);
    const bs = L.badge.size * W, ns = L.name.size * W;  // padding and widest width keep the first design's proportions
    if ("letterSpacing" in c) c.letterSpacing = `${bs * 2 / 27}px`;
    const badge = pill(c, "I’LL BE ATTENDING", L.badge.x * W, L.badge.y * H, Math.round(bs), YELLOW, GREEN_DEEP, bs * 32 / 27, bs * 420 / 27);
    if ("letterSpacing" in c) c.letterSpacing = "0px";
    const nameBox = pill(c, name || "Your Name", L.name.x * W, L.name.y * H, Math.round(ns), "#fff",
                         name ? GREEN_DEEP : "#9aa89f", ns * 36 / 46, ns * 476 / 46);
    return { photo: { x, y, r: r + 16 * s }, badge, name: nameBox };
  }

  // Look for the calmest part of the poster for the overlay: text, logos and edges are "busy", plain areas are not.
  // Tries big sizes first and settles for a smaller one only when that finds a clearly calmer place.
  function findSpot(poster) {
    const [PW, PH] = sizeOf(poster);
    const W = 200, H = Math.round(PH * W / PW);
    const cv = document.createElement("canvas"); cv.width = W; cv.height = H;
    const g = cv.getContext("2d", { willReadFrequently: true });
    g.drawImage(poster, 0, 0, W, H);
    const px = g.getImageData(0, 0, W, H).data, lum = new Float32Array(W * H);
    for (let i = 0; i < W * H; i++) lum[i] = .299 * px[i * 4] + .587 * px[i * 4 + 1] + .114 * px[i * 4 + 2];
    const sum = new Float64Array((W + 1) * (H + 1));  // summed-area table of busyness
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      const i = y * W + x;
      const e = Math.min(80, (x + 1 < W ? Math.abs(lum[i] - lum[i + 1]) : 0) + (y + 1 < H ? Math.abs(lum[i] - lum[i + W]) : 0));
      sum[(y + 1) * (W + 1) + x + 1] = e + sum[y * (W + 1) + x + 1] + sum[(y + 1) * (W + 1) + x] - sum[y * (W + 1) + x];
    }
    const area = (x0, y0, x1, y1) => sum[y1 * (W + 1) + x1] - sum[y0 * (W + 1) + x1] - sum[y1 * (W + 1) + x0] + sum[y0 * (W + 1) + x0];
    const results = [];
    for (const rf of [.17, .15, .13, .11, .09]) {
      const r = rf * W, hw = Math.ceil(BOX.half * r), up = Math.ceil(BOX.top * r), down = Math.ceil(BOX.bottom * r);
      let best = null;
      for (let cy = up + 2; cy + down + 2 <= H; cy += 2) for (let cx = hw + 2; cx + hw + 2 <= W; cx += 2) {
        const cost = area(cx - hw, cy - up, cx + hw, cy + down) / ((2 * hw) * (up + down));
        if (!best || cost < best.cost) best = { cost, x: cx / W, y: cy / H, r: rf };
      }
      if (best) results.push(best);
    }
    if (!results.length) return { x: .5, y: .5, r: .12 };
    const calmest = Math.min(...results.map((b) => b.cost));
    return results.find((b) => b.cost <= calmest * 1.3 + 1);
  }

  return { draw, drawPhoto, clampPan, findSpot, textLayout, sizeOf };
})();
