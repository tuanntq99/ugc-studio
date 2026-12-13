/** Hàm thuần cho màn Nhân vật & Giọng (đợt 6a). Không đụng DOM. */
import { fmtNum } from "../format.js";
import { MOOD_NAMES } from "./storyboard.js";

export const NAME_RE = /^[a-z0-9][a-z0-9_-]*$/;
const BLOCKED = /^(voicestudio-design|omnivoice)/i;

export function speedText(n) {
  return `${fmtNum(Number(n), 2)}×`;
}

function srcText(s) {
  const k = String(s || "").split(":")[0];
  return { import: "Nhập file", record: "Thu mic", voicestudio: "VoiceStudio" }[k] || "Khác";
}

function consentText(c) {
  if (c === "self") return "giọng của tôi";
  if (String(c).startsWith("file:")) return "có bản đồng ý";
  return String(c || "");
}

/** "Nhập file · synthetic:veo · 4,5 s" */
export function voiceMeta(v) {
  const parts = [srcText(v.source), consentText(v.consent)];
  if (typeof v.duration_s === "number") parts.push(`${fmtNum(v.duration_s, 1)} s`);
  return parts.join(" · ");
}

/** form: {kind: self|file|synthetic|licensed, fileToken, note} -> {value, error}. value "file" đi kèm token riêng. */
export function consentFrom(form = {}) {
  const note = String(form.note || "").trim();
  switch (form.kind) {
    case "self": return { value: "self", error: null };
    case "file": return form.fileToken ? { value: "file", error: null } : { value: null, error: "Chọn file bản đồng ý" };
    case "synthetic":
      if (!note) return { value: null, error: "Ghi nguồn giọng AI (vd veo)" };
      if (BLOCKED.test(note)) return { value: null, error: "Không dùng mẫu do OmniVoice hay VoiceStudio design tạo ra" };
      return { value: `synthetic:${note}`, error: null };
    case "licensed": return note ? { value: `licensed:${note}`, error: null } : { value: null, error: "Ghi chú giấy phép" };
    default: return { value: null, error: "Chọn căn cứ đồng ý" };
  }
}

export function nameError(s, existing = []) {
  const v = String(s || "");
  if (!v) return "Nhập tên giọng";
  if (!NAME_RE.test(v)) return "Tên chỉ dùng chữ thường không dấu, số, - và _";
  if (existing.includes(v)) return "Đã có giọng tên này";
  return null;
}

export function lockLine(oldName, newName) {
  return `${oldName || "(giọng ngoài thư viện)"} → ${newName}`;
}

export function dirty(saved, cur) {
  return saved.pick !== cur.pick || Math.abs(Number(saved.speed) - Number(cur.speed)) > 1e-6;
}

export function trialHint(sec) {
  return `Mất khoảng ${Math.max(1, Math.round(Number(sec) / 60))} phút`;
}

/**
 * Khối câu mẫu cảm xúc. cv: kết quả voice_char; trial: kết quả job voice_moods ({dir, moods}) gắn thêm `ref`
 * (ref_wav lúc tạo). state: "new" bản vừa tạo cho đúng giọng đang khóa (chưa lưu), "ready" đã lưu và hợp lệ,
 * "stale" chỉ có bản vừa tạo cho giọng khác, "none" chưa có. rows rỗng khi none/stale; rel null thì không có ▶.
 */
export function moodBlock(cv, trial) {
  const keys = Object.keys(MOOD_NAMES);
  const fresh = trial && trial.moods && trial.ref === (cv && cv.ref_wav);
  if (fresh) {
    return { state: "new", rows: keys.map((key) => {
      const m = trial.moods[key] || {};
      return { key, label: MOOD_NAMES[key], rel: m.rel || null, kind: "moodtrial" };
    }) };
  }
  if (cv && cv.moods_ok) return { state: "ready", rows: keys.map((key) => ({ key, label: MOOD_NAMES[key], rel: `${key}.wav`, kind: "mood" })) };
  return { state: trial && trial.moods ? "stale" : "none", rows: [] };
}
