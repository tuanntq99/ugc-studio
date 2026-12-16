/** Logic thuần của editor storyboard: không đụng DOM, luôn trả bản mới. */

export const TYPE_NAMES = { talk: "Nói", action: "Hành động", insert: "Chèn ảnh", library: "Thư viện", broll: "B-roll sản phẩm" };

/** Cảm xúc giọng của câu thoại (đợt 6b). Khóa/nhãn trùng scripts/moods.py và voices.MOOD_LABELS. */
export const MOOD_NAMES = { hoi: "Hỏi", haohung: "Hào hứng", nhonhe: "Nhỏ nhẹ", chot: "Chốt" };

export const totalDur = (shots) => Math.round(shots.reduce((a, s) => a + (Number(s.dur) || 0), 0) * 100) / 100;

/** Phần trăm bề rộng từng khúc của thanh thời gian (tổng 100). */
export function timelineWidths(shots) {
  const t = shots.reduce((a, s) => a + Math.max(Number(s.dur) || 0, 0), 0);
  if (!t) return shots.map(() => 0);
  return shots.map((s) => (Math.max(Number(s.dur) || 0, 0) / t) * 100);
}

/** Đổi chỗ phần tử from -> to (chỉ số sau khi bỏ khỏi chỗ cũ). Ngoài biên thì giữ nguyên. */
export function reorder(list, from, to) {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list;
  const out = list.slice();
  const [x] = out.splice(from, 1);
  out.splice(to, 0, x);
  return out;
}

/** Đánh lại id s1..sN theo thứ tự hiện tại. */
export const renumber = (shots) => shots.map((s, i) => ({ ...s, id: `s${i + 1}` }));

export function addShot(shots, pose = "") {
  const s = { id: "", type: "talk", dur: 3, line: "" };
  if (pose) s.keyframe = pose;
  return renumber([...shots, s]);
}

export const removeShot = (shots, i) => renumber(shots.filter((_, k) => k !== i));

/** Đặt trường; rỗng ("" hoặc null) thì bỏ khóa. Đổi loại thì chuyển lời giữa line (talk) và vo (loại khác). */
export function setField(shots, i, key, value) {
  return shots.map((s, k) => {
    if (k !== i) return s;
    const n = { ...s };
    if (value === "" || value == null) delete n[key]; else n[key] = value;
    if (key === "type") {
      const from = s.type === "talk" ? "line" : "vo";
      const to = value === "talk" ? "line" : "vo";
      if (from !== to && n[from] && !n[to]) { n[to] = n[from]; delete n[from]; }
    }
    return n;
  });
}

export const textField = (shot) => (shot.type === "talk" ? "line" : "vo");
export const shotText = (shot) => shot.line || shot.vo || "";

/** Gom mục validate theo cảnh: {byShot: {id: [items]}, general: [items không gắn cảnh]}. */
export function groupIssues(items) {
  const byShot = {}, general = [];
  for (const it of items || []) {
    if (it.shot) (byShot[it.shot] ||= []).push(it); else general.push(it);
  }
  return { byShot, general };
}

/** Lệnh tạo keyframe còn thiếu, chạy từ thư mục real-character. Giá trị đều là mã slug/tên tư thế từ danh sách có sẵn. */
export function genKeyframesCommand({ char, location, product, poses }) {
  const uniq = [...new Set(poses.filter(Boolean))];
  const p = uniq.length ? ` --poses ${uniq.join(",")}` : "";
  return `python scripts/gen_keyframes.py --char ${char} --loc ${location} --product ${product}${p}`;
}

/** Ngăn xếp Undo/Redo thuần cho mảng cảnh trong ③b (tối đa maxEntries bước). */
export function createHistory(initial, maxEntries = 30) {
  return { past: [], present: structuredClone(initial), future: [], max: maxEntries };
}

export function pushHistory(h, next) {
  const snap = structuredClone(next);
  if (JSON.stringify(snap) === JSON.stringify(h.present)) return h;
  const past = [...h.past, structuredClone(h.present)].slice(-h.max);
  return { ...h, past, present: snap, future: [] };
}

export function undoHistory(h) {
  if (!h.past.length) return null;
  const prev = h.past[h.past.length - 1];
  return {
    ...h,
    past: h.past.slice(0, -1),
    present: structuredClone(prev),
    future: [structuredClone(h.present), ...h.future].slice(0, h.max),
  };
}

export function redoHistory(h) {
  if (!h.future.length) return null;
  const next = h.future[0];
  return {
    ...h,
    past: [...h.past, structuredClone(h.present)].slice(-h.max),
    present: structuredClone(next),
    future: h.future.slice(1),
  };
}
