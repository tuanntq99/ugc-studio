/** Hàm thuần xử lý danh sách & biểu mẫu Kho công thức kịch bản (Step 3a). */

export const MAX_PROMPT_CHARS = 2000;
export const SLUG_RE = /^[a-z0-9]+(?:[-_][a-z0-9]+)*$/;
export const PACE_LABELS = { sat: "Sát", gon: "Gọn", vua: "Vừa" };
export const TYPE_SET = new Set(["talk", "action", "library"]);
export const MOOD_SET = new Set(["hoi", "haohung", "nhonhe", "chot"]);

const round1 = (n) => Math.round(Number(n) * 10) / 10;

/**
 * Xếp công thức hợp ngành sản phẩm lên trước và gắn `recommended: true`.
 * Ngành "chung" không tự nhận là khớp riêng trừ khi ngành sản phẩm cũng là "chung" / rỗng.
 */
export function rankPatternsForCategory(patterns, category) {
  const list = Array.isArray(patterns) ? patterns : [];
  const q = String(category || "").trim().toLowerCase();
  const mapped = list.map((p) => {
    const cats = (p.categories || []).map((c) => String(c || "").trim().toLowerCase()).filter(Boolean);
    const matched = !!q && cats.some((c) => c !== "chung" && (q.includes(c) || c.includes(q)));
    return { ...p, recommended: Boolean(p.recommended || matched) };
  });
  if (!q) return mapped;
  return mapped.sort((a, b) => Number(b.recommended) - Number(a.recommended));
}

/** Tóm tắt số nhịp và tổng khung giây ước tính của danh sách beats. */
export function beatSummary(beats) {
  if (!Array.isArray(beats) || !beats.length) return "—";
  let lo = 0;
  let hi = 0;
  for (const b of beats) {
    const dr = Array.isArray(b.dur_range) ? b.dur_range : [2.2, 3.0];
    lo += Number(dr[0]) || 0;
    hi += Number(dr[1]) || 0;
  }
  return `${beats.length} nhịp · ~${round1(lo)}–${round1(hi)}s`;
}

/** Đổi mảng beats sang chuỗi nhiều dòng để sửa nhanh trong modal. */
export function formatBeatsText(beats) {
  if (!Array.isArray(beats) || !beats.length) return "";
  return beats.map((b) => {
    const dr = Array.isArray(b.dur_range) ? b.dur_range : [2.2, 3.0];
    return `${b.type || "talk"}|${round1(dr[0])}-${round1(dr[1])}|${b.mood || "nhonhe"}|${b.role || "beat"}|${b.guide || ""}`;
  }).join("\n");
}

/** Phân tích chuỗi nhiều dòng `<type>|<min>-<max>|<mood>|<role>|<guide>` thành beats[]. */
export function parseBeatsText(text) {
  const lines = String(text || "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  const beats = [];
  for (let i = 0; i < lines.length; i += 1) {
    const parts = lines[i].split("|").map((s) => s.trim());
    if (parts.length < 5) {
      return { ok: false, error: `Dòng nhịp #${i + 1} phải đủ 5 phần phân cách bởi '|': loại|min-max|mood|vai trò|hướng dẫn.` };
    }
    const [typ, span, mood, role, ...rest] = parts;
    const guide = rest.join("|").trim();
    if (!TYPE_SET.has(typ)) return { ok: false, error: `Dòng #${i + 1}: loại cảnh chỉ nhận talk, action hoặc library.` };
    const m = span.match(/^(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)$/);
    if (!m) return { ok: false, error: `Dòng #${i + 1}: khung giây phải dạng min-max (vd 2.2-3.0).` };
    const lo = Number(m[1]);
    const hi = Number(m[2]);
    if (lo < 1.0 || hi > 6.0 || lo > hi) return { ok: false, error: `Dòng #${i + 1}: khung giây phải trong 1.0–6.0s.` };
    if (!MOOD_SET.has(mood)) return { ok: false, error: `Dòng #${i + 1}: cảm xúc phải là hoi, haohung, nhonhe hoặc chot.` };
    if (!guide) return { ok: false, error: `Dòng #${i + 1}: hướng dẫn không được để trống.` };
    beats.push({ role: role || `beat_${i + 1}`, type: typ, dur_range: [lo, hi], mood, guide });
  }
  return { ok: true, beats };
}

/** Kiểm tra dữ liệu biểu mẫu thêm/sửa công thức trước khi gửi Python save_pattern. */
export function validatePatternForm(form) {
  const id = String(form?.id || "").trim();
  const name = String(form?.name || "").trim();
  const pace = String(form?.pace_hint || "sat").trim();
  const categories = String(form?.categoriesText || "chung").split(",").map((s) => s.trim()).filter(Boolean);
  const hooks = String(form?.hooksText || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const styleNotes = String(form?.styleText || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const avoid = String(form?.avoidText || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const sourceRefs = Array.isArray(form?.source_refs) ? form.source_refs : [];

  if (!id || id.length > 60 || !SLUG_RE.test(id)) {
    return { ok: false, error: "Mã công thức chỉ dùng chữ thường a-z, số 0-9, '-' hoặc '_', tối đa 60 ký tự." };
  }
  if (!name || name.length > 120) {
    return { ok: false, error: "Tên công thức phải có và không quá 120 ký tự." };
  }
  if (!PACE_LABELS[pace]) {
    return { ok: false, error: "Nhịp gợi ý không hợp lệ." };
  }
  if (!hooks.length) {
    return { ok: false, error: "Cần ít nhất 1 câu hook mẫu." };
  }
  const parsed = parseBeatsText(form?.beatsText || "");
  if (!parsed.ok) return parsed;
  if (parsed.beats.length < 3 || parsed.beats.length > 10) {
    return { ok: false, error: "Chuỗi nhịp phải gồm 3–10 dòng." };
  }
  return {
    ok: true,
    data: {
      id,
      name,
      categories: categories.length ? categories : ["chung"],
      pace_hint: pace,
      hooks,
      beats: parsed.beats,
      style_notes: styleNotes,
      avoid,
      source_refs: sourceRefs,
    },
  };
}

/** Ước tính số ký tự khi nạp công thức vào prompt Claude (khớp patterns.format_for_prompt). */
export function estimatePromptLength(form) {
  const name = String(form?.name || "").trim() || "(chưa đặt tên)";
  const pace = String(form?.pace_hint || "sat").trim() || "sat";
  const hooks = Array.isArray(form?.hooks)
    ? form.hooks
    : String(form?.hooksText || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const styleNotes = Array.isArray(form?.style_notes)
    ? form.style_notes
    : String(form?.styleText || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const avoid = Array.isArray(form?.avoid)
    ? form.avoid
    : String(form?.avoidText || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const parsed = Array.isArray(form?.beats)
    ? { ok: true, beats: form.beats }
    : parseBeatsText(form?.beatsText || "");
  const beats = parsed.ok ? parsed.beats : [];

  const lines = [
    `Công thức tham khảo về nhịp & cách mở bài — "${name}" (CHỈ gợi ý cấu trúc & văn phong; luật policy TikTok Shop, facts, banned_phrases và cấm lời chứng thực giả luôn có ưu tiên CAO HƠN):`,
    `- Nhịp gợi ý: ${pace}`,
    "- Khung hook mở bài (thay slot bằng đúng facts của sản phẩm):",
    ...hooks.map((hk) => `  * ${hk}`),
    "- Chuỗi nhịp cảnh gợi ý:",
    ...beats.map((b, i) => `  ${i + 1}. [${b.type} · ${b.dur_range[0]}-${b.dur_range[1]}s · ${b.mood}] (${b.role}): ${b.guide}`),
  ];
  if (styleNotes.length) lines.push("- Văn phong: " + styleNotes.join("; "));
  if (avoid.length) lines.push("- Tránh: " + avoid.join("; "));
  return lines.join("\n").length;
}

