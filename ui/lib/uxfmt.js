/** Hàm thuần cho UX polish (part13): lọc video, nhãn phiên bản, trạng thái nháp, gom kiểm tra máy. */

export function filterVideos(videos = [], infos = [], { status = "", query = "" } = {}) {
  const q = String(query || "").trim().toLowerCase();
  const list = Array.isArray(videos) ? videos : [];
  const infoList = Array.isArray(infos) ? infos : [];
  const out = [];
  for (let i = 0; i < list.length; i++) {
    const v = list[i];
    if (!v) continue;
    const rawInfo = infoList[i];
    const info = rawInfo && !rawInfo.error ? rawInfo : null;
    if (q) {
      const hay = `${v.id || ""} ${v.product || ""} ${v.char || ""} ${v.location || ""}`.toLowerCase();
      if (!hay.includes(q)) continue;
    }
    const isDone = Boolean(info && info.mp4 && !info.interrupted);
    const pol = info && info.policy !== undefined ? info.policy : v.policy;
    if (status === "wip" && isDone) continue;
    if (status === "done" && !isDone) continue;
    if (status === "policy_pass" && pol !== "pass") continue;
    if (status === "policy_fail" && pol !== "fail" && pol !== "unchecked") continue;
    out.push({ v, info, index: i });
  }
  return out;
}

export function versionBanner(v) {
  if (!v) return "";
  return v === "dev" ? "Bản mã nguồn" : `Phiên bản v${v}`;
}

export function draftBadge(draftAt) {
  if (!draftAt) return { saved: false, text: "Chưa lưu nháp" };
  const d = draftAt instanceof Date ? draftAt : new Date(draftAt);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return { saved: true, text: `Đã lưu nháp ${hh}:${mm}` };
}

export function splitDoctorChecks(checks = []) {
  const list = Array.isArray(checks) ? checks : [];
  return {
    attention: list.filter((c) => c && !c.ok),
    passed: list.filter((c) => c && c.ok),
  };
}

