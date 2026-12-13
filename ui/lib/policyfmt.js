/** Helper thuần cho khối Policy ở ⑤ và chip ở danh sách Video (không DOM, test bằng node). */

/** Câu ô tự xác nhận, đúng spec §5.3. M4 chung chung vì API chưa trả tên SKU phụ. */
export const MANUAL_TEXT = {
  M1: "Link giỏ hàng gắn vào video là đúng sản phẩm này (đúng loại, mẫu, số lượng)",
  M2: "Đã bật nhãn “Nội dung do AI tạo” khi đăng",
  M3: "Đã chạy Tiền kiểm trong app TikTok và không bị báo lỗi",
  M4: "Sản phẩm phụ cũng có link, hoặc caption ghi rõ là quà tặng kèm",
};

const NOT_READY = "Video đã xong — chưa đạt policy TikTok Shop, xem khối bên dưới trước khi đăng.";

/** Đồng hồ m:ss. */
export function clock(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Tách mục theo nhóm: S* → Kịch bản, F* → Khung hình. */
export function groupItems(items) {
  const list = Array.isArray(items) ? items : [];
  return {
    script: list.filter((i) => String(i.code || "").startsWith("S")),
    frames: list.filter((i) => String(i.code || "").startsWith("F")),
  };
}

/** Số ô tự xác nhận bắt buộc còn chưa tick. */
export function manualMissing(st) {
  const manual = (st && st.manual) || {};
  return ((st && st.required) || []).filter((c) => !manual[c]).length;
}

/** Hiệu lực: pass/fail chỉ tính khi chưa hết hạn. */
function effective(st) {
  if (!st || st.stale) return "unchecked";
  return st.status === "pass" || st.status === "fail" ? st.status : "unchecked";
}

/** Một dòng mục: ✓ ok · ⚠ warn · ✗ error (mức lạ coi như lỗi). */
export function itemLine(item) {
  const it = item || {};
  // msg của mục S có tiền tố "Policy: " cho danh sách lỗi ở ③; trong khối Policy ở ⑤ thì thừa
  const text = `${it.code || ""} ${String(it.msg || "").replace(/^Policy:\s*/, "")}`.trim();
  if (it.level === "ok") return { mark: "✓", cls: "ok", text };
  if (it.level === "warn") return { mark: "⚠", cls: "warn", text };
  return { mark: "✗", cls: "bad", text };
}

/** Tóm tắt: chưa đạt → "Chưa đạt · 2 lỗi · 2 cảnh báo · 2/3 ô chưa tick"; đạt → "Kịch bản 7/7 · …". */
export function summary(st) {
  const eff = effective(st);
  const items = (st && st.items) || [];
  if (eff === "fail") {
    const err = items.filter((i) => i.level === "error").length;
    const warn = items.filter((i) => i.level === "warn").length;
    const miss = manualMissing(st);
    const total = ((st && st.required) || []).length;
    const parts = ["Chưa đạt"];
    if (err) parts.push(`${err} lỗi`);
    if (warn) parts.push(`${warn} cảnh báo`);
    if (miss) parts.push(`${miss}/${total} ô chưa tick`);
    return parts.join(" · ");
  }
  if (eff === "pass") {
    const g = groupItems(items);
    const okOf = (l) => l.filter((i) => i.level !== "error").length;
    const frameWarn = g.frames.filter((i) => i.level === "warn").length;
    const total = ((st && st.required) || []).length;
    return [
      `Kịch bản ${okOf(g.script)}/${g.script.length}`,
      `Khung hình ${okOf(g.frames)}/${g.frames.length}${frameWarn ? ` (${frameWarn} cảnh báo)` : ""}`,
      `Tự xác nhận ${total - manualMissing(st)}/${total}`,
    ].join(" · ");
  }
  return "Chưa kiểm";
}

/** Chip trạng thái khối. elapsedSec chỉ dùng khi đang kiểm. */
export function statusChip(st, elapsedSec = 0) {
  if (st && st.running) return { cls: "run", text: `Đang kiểm… ${clock(elapsedSec)}` };
  const eff = effective(st);
  if (eff === "pass") return { cls: "ok", text: "✓ Đạt — sẵn sàng đăng" };
  if (eff === "fail") return { cls: "bad", text: summary(st) };
  return { cls: "n", text: "Chưa kiểm" };
}

/** Dòng trạng thái ở thẻ video: chỉ "pass" mới được nói "sẵn sàng". */
/** Video có chọn kiểm policy TikTok không (policy_status.platforms). Chưa nạp → coi như bật. */
export function policyOn(st) {
  return !st || !Array.isArray(st.platforms) || st.platforms.includes("tiktok");
}

export function noteText(status) {
  if (status === "off") return "Xong — video này không kiểm policy (chưa chọn nền tảng).";
  return status === "pass" ? "Xong — đạt policy, sẵn sàng đăng." : NOT_READY;
}

/** Chip cạnh tiêu đề "Video đã xong": "● Policy: Đạt | Chưa đạt | Chưa kiểm | Đang kiểm". */
export function headChip(st) {
  if (!policyOn(st)) return { cls: "n", text: "● Policy: Không kiểm" };
  if (st && st.running) return { cls: "run", text: "● Policy: Đang kiểm" };
  const eff = effective(st);
  if (eff === "pass") return { cls: "ok", text: "● Policy: Đạt" };
  if (eff === "fail") return { cls: "bad", text: "● Policy: Chưa đạt" };
  return { cls: "n", text: "● Policy: Chưa kiểm" };
}

/** Mục nào có nút "Sửa ở ③" (edit) và "Sửa theo gợi ý" (suggest). Mục đạt thì không cần sửa. */
export function fixable(item) {
  const it = item || {};
  if (it.level === "ok") return { edit: false, suggest: false };
  const code = String(it.code || "");
  const hasShot = typeof it.shot === "string" && it.shot !== "";
  return { edit: hasShot || code === "S1" || code === "S2", suggest: code === "F2" && hasShot };
}

/** Lựa chọn mặc định cho hộp "Sửa theo gợi ý" từ kết quả policy_fix_options. */
export function fixChoice(opts) {
  const o = opts || {};
  const poses = Array.isArray(o.poses) ? o.poses : [];
  const refs = Array.isArray(o.refs) ? o.refs : [];
  const canPose = o.type === "talk" && poses.length > 0;
  const canInsert = refs.length > 0;
  let mode = o.default === "pose" ? "pose" : "insert";
  if (mode === "pose" && !canPose) mode = "insert";
  if (mode === "insert" && !canInsert && canPose) mode = "pose";
  return {
    canPose, canInsert, mode,
    pose: poses.includes("free") ? "free" : poses[0] || null,
    ref: refs.includes(o.default_ref) ? o.default_ref : refs[0] || null,
  };
}

/** Câu "còn gì" cho hộp hỏi khi Sao chép caption lúc chưa đạt. */
export function remainingText(st) {
  if (effective(st) !== "fail") return "Video chưa được kiểm policy, hoặc kết quả kiểm đã hết hạn.";
  const err = ((st && st.items) || []).filter((i) => i.level === "error").length;
  const miss = manualMissing(st);
  const parts = [];
  if (err) parts.push(`${err} lỗi`);
  if (miss) parts.push(`${miss} ô chưa tick`);
  return parts.length ? `Còn ${parts.join(" và ")}.` : "Còn mục chưa đạt.";
}

/** Chip ở danh sách Video; policy null (chưa có mp4 / kịch bản) → không chip. */
export function listChip(policy) {
  if (policy === "pass") return { cls: "ok", text: "✓ Policy đạt" };
  if (policy === "fail") return { cls: "bad", text: "✗ Policy chưa đạt" };
  if (policy === "unchecked") return { cls: "n", text: "Policy chưa kiểm" };
  return null;
}
