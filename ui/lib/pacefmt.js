/** Nhịp ghép (Vừa / Gọn / Dồn dập): nhãn, lời giải thích, khoảng tổng theo nhịp. Hàm thuần, test bằng node. */
export const PACES = [
  { key: "vua", label: "Vừa", note: "Nghỉ giữa câu như cũ." },
  { key: "gon", label: "Gọn", note: "Nghỉ ~0,25 s giữa câu, video ngắn đi ~15%." },
  { key: "sat", label: "Dồn dập", note: "Nghỉ ~0,1 s giữa câu, video ngắn đi ~20%." },
];

/** Nhịp của shots.json; thiếu hoặc sai = "vua". */
export const paceOf = (shots) => {
  const p = shots && shots.pace;
  return PACES.some((x) => x.key === p) ? p : "vua";
};

export const paceNote = (pace) => (PACES.find((x) => x.key === pace) || PACES[0]).note;

/** Khoảng tổng [lo, hi] theo nhịp; limits.total_by_pace thiếu thì lùi về limits.total. */
export function totalRange(limits, pace) {
  const by = limits && limits.total_by_pace;
  const p = PACES.some((x) => x.key === pace) ? pace : "vua";
  if (by && Array.isArray(by[p])) return by[p];
  return limits.total;
}

/** Gọi set_pace. Trả {pace} (nhịp đang có hiệu lực) và {error} nếu lỗi — lỗi thì giữ nhịp cũ. */
export async function applyPace(api, vid, cur, next) {
  let r;
  try { r = await api.set_pace(vid, next); }
  catch (e) { r = { error: { message: String((e && e.message) || e) } }; }
  if (!r || r.error || r.ok === false) {
    return { pace: cur, error: (r && r.error && r.error.message) || "Không đổi được nhịp ghép." };
  }
  return { pace: r.pace || next };
}

/** Màn ⑤ sau khi đổi nhịp thành công: màn xong về preflight (video không còn khớp mp4), màn khác giữ nguyên. */
export const viewAfterPace = (view) => (view === "done" ? "preflight" : view);
