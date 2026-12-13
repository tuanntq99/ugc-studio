/** Helper thuần cho ④ ghép ảnh và ⑤ render (không DOM, test bằng node). */

/** Chip trạng thái một video trong danh sách Video. info: {mp4, interrupted}. */
export function videoChips(info) {
  const i = info || {};
  const second = i.mp4 ? { cls: "ok", text: "④ ⑤ xong" }
    : i.interrupted ? { cls: "warn", text: "dở dang" }
    : { cls: "n", text: "④ ⑤ sẵn sàng" };
  return [{ cls: "ok", text: "① ② ③ xong" }, second];
}

// ---------- ④ ghép ảnh ----------

/** Chip trạng thái tư thế: done | cand | none. */
export function poseChip(status, n) {
  if (status === "done") return { cls: "ok", text: "Đã chốt" };
  if (status === "cand") return { cls: "warn", text: `Có ${n} ứng viên` };
  return { cls: "n", text: "Chưa có" };
}

/** Số một chữ số thập phân, dấu phẩy kiểu Việt: 0.916 → "0,9". */
function vn1(x) {
  return (Math.round(x * 10) / 10).toFixed(1).replace(".", ",");
}

/** Điểm mặt: "mặt 0,9" hoặc "mặt —" khi chưa có điểm. */
export function faceText(face) {
  return typeof face === "number" && Number.isFinite(face) ? `mặt ${vn1(face)}` : "mặt —";
}

/** Chip điểm mặt theo cờ đạt ngưỡng; chưa chấm → null. */
export function faceChip(face, ok) {
  if (ok === false) return { cls: "bad", text: "mặt lệch" };
  if (ok === true) return { cls: "ok", text: "mặt đạt" };
  return null;
}

/** Chip nhãn sản phẩm: "ok" | "warn" | null. */
export function labelChip(label) {
  if (label === "ok") return { cls: "ok", text: "nhãn sạch" };
  if (label === "warn") return { cls: "warn", text: "xem lại nhãn" };
  return null;
}

/** Nút hành động của dòng tư thế: none → gen, cand → more, done → change. */
export function poseAction(status) {
  if (status === "done") return "change";
  if (status === "cand") return "more";
  return "gen";
}

/** Dòng ghi chú thanh đáy ④. */
export function missingText(n) {
  return n > 0 ? `còn ${n} tư thế chưa chốt` : "đủ tư thế để render";
}

// ---------- ⑤ render ----------

/** Dòng trạng thái từ ảnh chụp tiến độ (null = chưa chạy). */
export function statusLine(p) {
  if (!p || !p.stage) return "Chưa chạy";
  switch (p.stage) {
    case "validate": return "Đang đọc kịch bản…";
    case "voice": return "Đang đọc giọng…";
    case "render": return `Cảnh ${p.step}/${p.total}: ${p.shot || ""} ${p.type || ""}`.trim();
    case "assemble": return "Đang dựng video…";
    case "done": return "Xong";
    case "error": return "Đã dừng";
    case "keyframes": return p.message || "Đang tạo keyframe…";
    default: return "Chưa chạy";
  }
}

/** % thanh tiến độ = số cảnh đã xong / tổng. assemble, done → 100; còn lại 0. */
export function barPct(p) {
  if (!p) return 0;
  if (p.stage === "done" || p.stage === "assemble") return 100;
  if (p.stage !== "render" || !p.total) return 0;
  const finished = (p.step || 0) - (p.message === "xong cảnh" ? 0 : 1);
  return Math.round((100 * Math.max(0, finished)) / p.total);
}

/** Trạng thái từng cảnh cho dải chip. shots PHẢI theo thứ tự pipeline (render_status trả `order`). */
export function shotStates(p, shots) {
  const list = shots || [];
  const all = (state) => list.map((s) => ({ id: s.id, state }));
  if (!p) return all("todo");
  if (p.stage === "assemble" || p.stage === "done") return all("done");
  if (p.stage !== "render" || !p.step) return all("todo");
  const cur = p.step - 1;
  const curState = p.message === "xong cảnh" ? "done" : p.message === "dùng lại cảnh có sẵn" ? "reused" : "running";
  return list.map((s, i) => ({ id: s.id, state: i < cur ? "done" : i === cur ? curState : "todo" }));
}

/** "còn khoảng 14 phút (ước tính)" + " · note" nếu có; minutes null → "". */
export function etaText(minutes, note) {
  if (minutes == null || !Number.isFinite(minutes)) return "";
  const base = `còn khoảng ${Math.max(1, Math.round(minutes))} phút (ước tính)`;
  return note ? `${base} · ${note}` : base;
}

/** Phút (số thực) → "4 phút" | "1 phút 15 s" | "30 s". */
export function minutesText(m) {
  const total = Math.max(0, Math.round((m || 0) * 60));
  const mm = Math.floor(total / 60), ss = total % 60;
  if (mm === 0) return `${ss} s`;
  return ss ? `${mm} phút ${ss} s` : `${mm} phút`;
}
