/** Hàm thuần định dạng và kiểm tra đầu vào cho màn Nhân vật & Giọng. Không đụng DOM. */

export const CHAR_ID_RE = /^[a-z0-9]+(?:[-_][a-z0-9]+)*$/;

export function slugifyCharId(name) {
  if (typeof name !== "string") return "";
  return name
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 32)
    .replace(/-+$/, "");
}

export function charIdError(id, existingIds = []) {
  const s = typeof id === "string" ? id.trim() : "";
  if (!s) return "Nhập mã nhân vật";
  if (s.length > 40) return "Mã nhân vật tối đa 40 ký tự";
  if (!CHAR_ID_RE.test(s)) return "Mã chỉ dùng chữ thường a-z, số 0-9, '-' hoặc '_'";
  if (existingIds.includes(s)) return "Mã nhân vật đã tồn tại";
  return "";
}

export function charCreateReady({ id, name, look, faceToken }, existingIds = []) {
  const idErr = charIdError(id, existingIds);
  if (idErr) return { ok: false, error: idErr };
  if (!name || !String(name).trim()) return { ok: false, error: "Nhập tên nhân vật" };
  if (!look || !String(look).trim()) return { ok: false, error: "Nhập mô tả ngoại hình (tiếng Anh ngắn cho prompt)" };
  if (!faceToken) return { ok: false, error: "Chọn ảnh gương mặt chính diện" };
  return { ok: true, error: "" };
}

export function viewSummary(views = []) {
  const list = Array.isArray(views) ? views : [];
  return {
    present: list.filter((v) => v && v.exists).length,
    total: list.length,
  };
}

export function hasLockedVoice(cv) {
  return Boolean(cv && typeof cv.ref_wav === "string" && cv.ref_wav.trim());
}

export function groupKeyframes(keyframes = []) {
  const map = new Map();
  for (const kf of Array.isArray(keyframes) ? keyframes : []) {
    if (!kf || !kf.rel) continue;
    const loc = kf.location || "_other";
    const prod = kf.product || "_shared";
    const key = `${loc}::${prod}`;
    if (!map.has(key)) {
      map.set(key, {
        location: loc,
        product: prod,
        label: prod === "_shared" ? `${loc} · Chung (không cầm SP)` : `${loc} · ${prod}`,
        items: [],
      });
    }
    map.get(key).items.push(kf);
  }
  return [...map.values()];
}
