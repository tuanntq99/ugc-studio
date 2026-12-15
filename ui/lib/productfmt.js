/** Hàm thuần hỗ trợ màn chi tiết & duyệt sản phẩm (#products/<pid>). */

export function bgToggleLabel(cleaned) {
  return cleaned ? "Dùng ảnh gốc" : "Tách nền trắng";
}

export function bgStatusText(cleaned, hasRaw) {
  if (cleaned) return "Đã tách nền trắng";
  return hasRaw ? "Đang dùng ảnh gốc" : "Ảnh cắt hiện tại";
}

export function brandOcrNote(brandOcr) {
  if (String(brandOcr || "").trim()) return "";
  return "Không có chữ nhãn — app sẽ bỏ qua bước sửa nhãn khi ghép khung đầu.";
}

export function buildProductPatch(edits = {}) {
  const patch = {
    name: String(edits.name || "").trim(),
    category: String(edits.category || "").trim(),
    can_stand: edits.can_stand !== false,
    facts: Array.isArray(edits.facts) ? [...edits.facts] : [],
    banned_phrases: Array.isArray(edits.banned) ? [...edits.banned] : [],
    promo: Array.isArray(edits.promo) ? [...edits.promo] : [],
    rules: Array.isArray(edits.rules) ? [...edits.rules] : [],
    disclaimer: String(edits.disclaimer || "").trim(),
  };
  if (edits.skus && typeof edits.skus === "object") {
    patch.skus = {};
    for (const [k, v] of Object.entries(edits.skus)) {
      if (!v || typeof v !== "object") continue;
      patch.skus[k] = {
        noun: String(v.noun || "").trim(),
        brand_ocr: String(v.brand_ocr || "").trim(),
      };
    }
  }
  return patch;
}
