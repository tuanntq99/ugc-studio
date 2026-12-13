/** Số kiểu Việt: dấu phẩy thập phân, dấu chấm hàng nghìn. */
export function fmtNum(n, digits) {
  const v = Number(n);
  if (!Number.isFinite(v)) return "";
  const s = digits == null ? String(v) : v.toFixed(digits);
  const [i, f] = s.split(".");
  const ip = i.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return f ? `${ip},${f}` : ip;
}

export function fmtElapsed(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  if (s < 60) return `${s} s`;
  return `${Math.floor(s / 60)} phút ${s % 60} s`;
}
