/** Sửa danh sách chip (facts, cụm cấm, khuyến mãi). Thuần: luôn trả mảng mới. */
export function addChip(list, text) {
  const t = String(text ?? "").replace(/\s+/g, " ").trim();
  if (!t) return { list, error: "Chưa nhập nội dung" };
  const low = t.toLowerCase();
  if (list.some((x) => String(x).toLowerCase() === low)) return { list, error: "Mục này đã có" };
  return { list: [...list, t] };
}

export function removeChip(list, index) {
  return list.filter((_, i) => i !== index);
}

export function editChip(list, index, text) {
  const t = String(text ?? "").replace(/\s+/g, " ").trim();
  if (!t) return removeChip(list, index);
  const low = t.toLowerCase();
  if (list.some((x, i) => i !== index && String(x).toLowerCase() === low)) return list;
  return list.map((x, i) => (i === index ? t : x));
}
