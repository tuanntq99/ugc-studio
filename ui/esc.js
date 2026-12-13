const MAP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

/** Thoát HTML. Mọi chữ từ Python/Claude chèn vào DOM phải qua đây (hoặc textContent). */
export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => MAP[c]);
}
