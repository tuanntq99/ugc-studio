/** Hàm thuần lọc & kiểm tra biểu mẫu cho Kho Kịch Bản, Kho Hook & Kho Action (#library). */

export const PLATFORM_LABELS = { tiktok: "TikTok Shop", shopee: "Shopee Video", shorts: "YouTube Shorts" };
export const FRAMEWORK_LABELS = {
  pas: "PAS Cấp tốc",
  skeptic: "Phản biện nghi ngờ",
  stress_test: "Test thực tế 1-Take",
  us_vs_them: "So sánh trực diện",
  comment_reply: "Đáp bình luận",
  three_reasons: "3 Lý do nhanh",
  unboxing_deal: "Mở hộp & Chồng Deal",
  custom: "Tùy chỉnh",
};
export const PATTERN_STATUS_LABELS = { winner: "Winner", tested: "Đã thử", draft: "Nháp" };
export const HOOK_TYPE_LABELS = {
  pain: "Nỗi đau",
  skeptic: "Phản biện",
  spec_number: "Con số / Thông số",
  comment_reply: "Đáp bình luận",
  mistake: "Sai lầm hay gặp",
  deal_unbox: "Mở hộp / Deal",
  custom: "Khác",
};
export const HOOK_STATUS_LABELS = { winner: "Winner", tested: "Đã thử", untested: "Chưa thử" };
export const ACTION_CAT_LABELS = {
  handheld: "Cầm tay",
  tabletop: "Đặt bàn",
  expression: "Biểu cảm",
  product_motion: "Thao tác SP",
};
export const ACTION_STATUS_LABELS = {
  winner: "Winner",
  tested: "Đạt",
  new: "Mới",
  review: "Cần xem lại",
};

const SLUG_RE = /^[a-z0-9]+(?:[-_][a-z0-9]+)*$/;

export function filterPatterns(items, { platform = "", status = "", query = "" } = {}) {
  const list = Array.isArray(items) ? items : [];
  const p = String(platform || "").trim().toLowerCase();
  const s = String(status || "").trim().toLowerCase();
  const q = String(query || "").trim().toLowerCase();
  return list.filter((it) => {
    if (p && !(it.platforms || []).includes(p)) return false;
    if (s && it.status !== s) return false;
    if (q) {
      const hay = [it.id, it.name, it.framework, ...(it.categories || []), ...(it.hooks || [])].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

export function filterHooks(items, { platform = "", hookType = "", status = "", query = "" } = {}) {
  const list = Array.isArray(items) ? items : [];
  const p = String(platform || "").trim().toLowerCase();
  const t = String(hookType || "").trim().toLowerCase();
  const s = String(status || "").trim().toLowerCase();
  const q = String(query || "").trim().toLowerCase();
  return list.filter((it) => {
    if (p && !(it.platforms || []).includes(p)) return false;
    if (t && it.hook_type !== t) return false;
    if (s && it.status !== s) return false;
    if (q) {
      const hay = [it.id, it.text, it.visual_cue, ...(it.categories || [])].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

export function filterActions(items, { category = "", source = "", status = "", query = "" } = {}) {
  const list = Array.isArray(items) ? items : [];
  const c = String(category || "").trim().toLowerCase();
  const src = String(source || "").trim().toLowerCase();
  const s = String(status || "").trim().toLowerCase();
  const q = String(query || "").trim().toLowerCase();
  return list.filter((it) => {
    if (c && it.category !== c) return false;
    if (src === "clip" && !it.has_clip) return false;
    if (src === "prompt" && it.has_clip) return false;
    if (s && it.status !== s) return false;
    if (q) {
      const hay = [it.id, it.label, it.prompt, it.category, ...(it.tags || [])].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

export function validateHookForm(form) {
  const id = String(form?.id || "").trim();
  const text = String(form?.text || "").trim();
  const hook_type = String(form?.hook_type || "custom").trim().toLowerCase();
  const status = String(form?.status || "tested").trim().toLowerCase();
  const visual_cue = String(form?.visual_cue || "").trim();
  const source_note = String(form?.source_note || "").trim();
  const categories = String(form?.categoriesText || "chung").split(",").map((x) => x.trim()).filter(Boolean);
  const platforms = Array.isArray(form?.platforms) && form.platforms.length ? form.platforms : ["tiktok"];
  if (!id || id.length > 60 || !SLUG_RE.test(id)) {
    return { ok: false, error: "Mã hook chỉ dùng a-z, 0-9, '-' hoặc '_' (tối đa 60 ký tự)." };
  }
  if (text.length < 6 || text.length > 200) {
    return { ok: false, error: "Câu hook phải dài từ 6 đến 200 ký tự." };
  }
  if (!HOOK_TYPE_LABELS[hook_type]) return { ok: false, error: "Loại hook không hợp lệ." };
  if (!HOOK_STATUS_LABELS[status]) return { ok: false, error: "Trạng thái hook không hợp lệ." };
  return {
    ok: true,
    data: {
      id,
      text,
      hook_type,
      platforms,
      categories: categories.length ? categories : ["chung"],
      status,
      visual_cue: visual_cue.slice(0, 160),
      source_note: source_note.slice(0, 120),
    },
  };
}

export function validateActionForm(form) {
  const id = String(form?.id || "").trim();
  const label = String(form?.label || "").trim();
  const type = String(form?.type || "action").trim().toLowerCase();
  const category = String(form?.category || "handheld").trim().toLowerCase();
  const status = String(form?.status || "new").trim().toLowerCase();
  const max_s = Number(form?.max_s ?? 5);
  const prompt = String(form?.prompt || "").trim();
  const tags = String(form?.tagsText || "").split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
  const one_shot_ok = Boolean(form?.one_shot_ok ?? true);

  if (!id || id.length > 60 || !SLUG_RE.test(id)) {
    return { ok: false, error: "Mã action chỉ dùng a-z, 0-9, '-' hoặc '_' (tối đa 60 ký tự)." };
  }
  if (type !== "action" && type !== "library") return { ok: false, error: "Loại chỉ nhận action hoặc library." };
  if (!ACTION_CAT_LABELS[category]) return { ok: false, error: "Nhóm hành động không hợp lệ." };
  if (!ACTION_STATUS_LABELS[status]) return { ok: false, error: "Trạng thái không hợp lệ." };
  if (!Number.isFinite(max_s) || max_s < 1 || max_s > 5) return { ok: false, error: "Thời lượng tối đa phải từ 1–5 giây." };
  if (prompt.length < 3 || prompt.length > 400) return { ok: false, error: "Prompt tiếng Anh phải dài 3–400 ký tự." };

  return {
    ok: true,
    data: {
      type,
      label: (label || id).slice(0, 80),
      category,
      status,
      max_s,
      one_shot_ok,
      tags: tags.slice(0, 10),
      prompt,
    },
  };
}

export function validateVideoUrlInput(raw) {
  const url = String(raw || "").trim();
  if (!url || url.length > 1000) {
    return { ok: false, url: "", error: "Hãy dán link video hợp lệ (tối đa 1000 ký tự)." };
  }
  if (url.startsWith("-") || /\s/.test(url)) {
    return { ok: false, url: "", error: "Link video không được chứa khoảng trắng." };
  }
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return { ok: false, url: "", error: "Link video phải bắt đầu bằng https:// hoặc http://." };
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { ok: false, url: "", error: "Chỉ hỗ trợ link http:// hoặc https://." };
  }
  const host = (parsed.hostname || "").toLowerCase();
  if (!host || host === "localhost" || host === "127.0.0.1" || host === "::1" || host.endsWith(".local")) {
    return { ok: false, url: "", error: "Không hỗ trợ tải từ địa chỉ nội bộ." };
  }
  return { ok: true, url, error: "" };
}
