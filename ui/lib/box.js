/** Toán khung kéo góc. Thuần, không đụng DOM. Khung = [x0, y0, x1, y1] theo điểm ảnh của ảnh GỐC. */
export const CORNERS = ["tl", "tr", "bl", "br"];
export const MIN_BOX = 8;
export const MIN_SIDE = 600;

const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);

/** Đưa khung về trong ảnh, mỗi cạnh ≥ min. */
export function clampBox(box, w, h, min = MIN_BOX) {
  let [x0, y0, x1, y1] = box.map((v) => Math.round(Number(v) || 0));
  if (x1 < x0) [x0, x1] = [x1, x0];
  if (y1 < y0) [y0, y1] = [y1, y0];
  x0 = clamp(x0, 0, Math.max(0, w - min));
  y0 = clamp(y0, 0, Math.max(0, h - min));
  x1 = clamp(x1, x0 + min, w);
  y1 = clamp(y1, y0 + min, h);
  return [x0, y0, x1, y1];
}

/** Kéo một góc tới (x, y) trong tọa độ ảnh gốc; góc đối diện đứng yên. */
export function moveCorner(box, corner, x, y, w, h, min = MIN_BOX) {
  let [x0, y0, x1, y1] = box;
  if (corner === "tl" || corner === "bl") x0 = clamp(Math.round(x), 0, x1 - min);
  else x1 = clamp(Math.round(x), x0 + min, w);
  if (corner === "tl" || corner === "tr") y0 = clamp(Math.round(y), 0, y1 - min);
  else y1 = clamp(Math.round(y), y0 + min, h);
  return [x0, y0, x1, y1];
}

export function cornerPoint(box, corner) {
  const [x0, y0, x1, y1] = box;
  return [corner === "tl" || corner === "bl" ? x0 : x1, corner === "tl" || corner === "tr" ? y0 : y1];
}

const KEYS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

/** Phím mũi tên: 1 px, giữ Shift 10 px. Trả khung mới, hoặc null nếu không phải phím mũi tên. */
export function nudgeCorner(box, corner, key, shift, w, h, min = MIN_BOX) {
  const d = KEYS[key];
  if (!d) return null;
  const step = shift ? 10 : 1;
  const [px, py] = cornerPoint(box, corner);
  return moveCorner(box, corner, px + d[0] * step, py + d[1] * step, w, h, min);
}

/** Tọa độ con trỏ (client) -> tọa độ ảnh gốc, theo hộp hiển thị rect {left, top, width, height}. */
export function toImage(clientX, clientY, rect, w, h) {
  const x = ((clientX - rect.left) / (rect.width || 1)) * w;
  const y = ((clientY - rect.top) / (rect.height || 1)) * h;
  return [clamp(x, 0, w), clamp(y, 0, h)];
}

export function boxSize(box) {
  return [box[2] - box[0], box[3] - box[1]];
}

/** Cảnh báo cạnh ngắn < 600 px (cùng ngưỡng với sku_images.size_warning). null nếu ổn. */
export function sizeWarning(box, minSide = MIN_SIDE) {
  const [w, h] = boxSize(box);
  if (Math.min(w, h) >= minSide) return null;
  return `Sản phẩm trong ảnh chỉ ${w}x${h} px (cạnh ngắn dưới ${minSide} px), có thể bị mờ khi dựng. Nên chụp gần hơn hoặc dùng ảnh gốc lớn hơn.`;
}

/** Khung mặc định giữa ảnh khi người dùng tự thêm. */
export function defaultBox(w, h) {
  return clampBox([w * 0.25, h * 0.2, w * 0.75, h * 0.8], w, h);
}
