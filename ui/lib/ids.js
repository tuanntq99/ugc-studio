/** Mã sản phẩm / khóa SKU. slugify khớp ugc_studio.store.slugify; regex khớp api.SLUG và api.SKU_KEY. */
export const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
export const SKU_KEY = /^[a-z0-9]+(?:[-_][a-z0-9]+)*$/;

export function slugify(name) {
  return String(name ?? "")
    .replace(/đ/g, "d").replace(/Đ/g, "D")
    .normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
    .toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

export const isSlug = (s) => SLUG.test(String(s ?? ""));
export const isSkuKey = (s) => SKU_KEY.test(String(s ?? ""));

/** Gợi ý mã không trùng: "ten", "ten-2", "ten-3"... */
export function uniqueId(base, existing) {
  const taken = new Set(existing);
  const b = base || "san-pham";
  if (!taken.has(b)) return b;
  let n = 2;
  while (taken.has(`${b}-${n}`)) n++;
  return `${b}-${n}`;
}

/** Khóa SKU gợi ý từ nhãn khoanh (vd. "bottle"), không trùng `taken`. */
export function suggestSkuKey(label, taken) {
  const base = slugify(label) || "sku";
  return uniqueId(base, taken);
}
