/** Đếm âm tiết, cùng luật với scripts/validate_shots.py::syllables: mỗi cụm chữ hoặc cụm số = 1, "video" = 2. */
export function syllables(text) {
  let n = 0;
  for (const w of String(text ?? "").match(/\p{L}+|\p{Nd}+/gu) || []) n += w.toLowerCase() === "video" ? 2 : 1;
  return n;
}

/** Tốc độ âm tiết/giây như validate_shots: n / max(dur - 0.3, 0.1). */
export function rate(n, dur) {
  return n / Math.max(Number(dur) - 0.3, 0.1);
}
