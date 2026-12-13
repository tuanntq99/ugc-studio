import { esc } from "../esc.js";
import { CORNERS, moveCorner, nudgeCorner, toImage } from "./box.js";

const CORNER_NAME = { tl: "trên trái", tr: "trên phải", bl: "dưới trái", br: "dưới phải" };
export const BOX_COLORS = ["#E0336A", "#2EC4A0", "#8B7CF6", "#FFB13D", "#3DE0FF", "#B6F36A"];

/**
 * Ảnh + khung kéo 4 góc. Tọa độ khung theo ảnh GỐC (w, h). Con trỏ: pointer events; bàn phím: mũi tên 1 px,
 * Shift 10 px (mỗi góc là một <button>, Tab tới được).
 * boxes: [{id, box, color, label, dim?}]. onChange(id, box) khi khung đổi.
 */
export function createBoxEditor(host, { url, w, h, alt, onChange }) {
  host.textContent = "";
  const wrap = document.createElement("div");
  wrap.className = "bx";
  wrap.style.maxWidth = `calc(60vh * ${(w / h).toFixed(4)})`;
  wrap.style.margin = "0 auto";
  const img = document.createElement("img");
  img.alt = alt || "";
  img.draggable = false;
  img.src = url;
  const layer = document.createElement("div");
  layer.className = "bx-layer";
  wrap.append(img, layer);
  host.append(wrap);
  let boxes = [];
  const els = new Map();

  const pct = (v, total) => `${(v / total) * 100}%`;

  function place(id) {
    const b = boxes.find((x) => x.id === id);
    const e = els.get(id);
    if (!b || !e) return;
    const [x0, y0, x1, y1] = b.box;
    Object.assign(e.rect.style, { left: pct(x0, w), top: pct(y0, h), width: pct(x1 - x0, w), height: pct(y1 - y0, h) });
    for (const c of CORNERS) {
      const hx = c === "tl" || c === "bl" ? x0 : x1;
      const hy = c === "tl" || c === "tr" ? y0 : y1;
      const hnd = e.handles[c];
      hnd.style.left = pct(hx, w);
      hnd.style.top = pct(hy, h);
      hnd.setAttribute("aria-label", `Góc ${CORNER_NAME[c]} của khung ${b.label}: x ${hx}, y ${hy}. Mũi tên dịch 1 px, giữ Shift dịch 10 px`);
    }
  }

  function apply(id, nb) {
    const b = boxes.find((x) => x.id === id);
    if (!b || nb.every((v, i) => v === b.box[i])) return;
    b.box = nb;
    place(id);
    if (onChange) onChange(id, nb);
  }

  function build() {
    layer.textContent = "";
    els.clear();
    for (const b of boxes) {
      const rect = document.createElement("div");
      rect.className = "bx-rect" + (b.dim ? " dim" : "");
      rect.style.borderColor = b.color;
      const tag = document.createElement("span");
      tag.className = "bx-tag";
      tag.style.background = b.color;
      tag.textContent = b.label;
      rect.append(tag);
      layer.append(rect);
      const handles = {};
      for (const c of CORNERS) {
        const hnd = document.createElement("button");
        hnd.type = "button";
        hnd.className = "bx-h";
        hnd.dataset.corner = c;
        const dot = document.createElement("i");
        dot.style.background = b.color;
        hnd.append(dot);
        layer.append(hnd);
        handles[c] = hnd;
        hnd.addEventListener("pointerdown", (e) => {
          e.preventDefault();
          try { hnd.setPointerCapture(e.pointerId); } catch (_) { /* con trỏ giả lập */ }
          hnd.dataset.drag = "1";
          hnd.focus();
        });
        hnd.addEventListener("pointermove", (e) => {
          if (!hnd.dataset.drag) return;
          const cur = boxes.find((x) => x.id === b.id);
          const [x, y] = toImage(e.clientX, e.clientY, img.getBoundingClientRect(), w, h);
          apply(b.id, moveCorner(cur.box, c, x, y, w, h));
        });
        const end = (e) => {
          delete hnd.dataset.drag;
          try { if (hnd.hasPointerCapture(e.pointerId)) hnd.releasePointerCapture(e.pointerId); } catch (_) { /* bỏ qua */ }
        };
        hnd.addEventListener("pointerup", end);
        hnd.addEventListener("pointercancel", end);
        hnd.addEventListener("keydown", (e) => {
          const cur = boxes.find((x) => x.id === b.id);
          const nb = nudgeCorner(cur.box, c, e.key, e.shiftKey, w, h);
          if (!nb) return;
          e.preventDefault();
          apply(b.id, nb);
        });
      }
      els.set(b.id, { rect, handles });
      place(b.id);
    }
  }

  return {
    el: wrap,
    img,
    setBoxes(list) { boxes = list.map((x) => ({ ...x, box: [...x.box] })); build(); },
    getBox(id) { const b = boxes.find((x) => x.id === id); return b ? [...b.box] : null; },
    setBox(id, box) { const b = boxes.find((x) => x.id === id); if (b) { b.box = [...box]; place(id); } },
  };
}

export { esc };
