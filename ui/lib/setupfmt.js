/** Định dạng và luật cho màn Cài đặt lần đầu. Thuần, không đụng DOM. */

/** 20.5 → "20,5 GB"; số nguyên bỏ phần lẻ; từ 1024 GB trở lên đổi sang TB. */
export function fmtGB(n) {
  if (n == null || n === "") return "";
  let v = Number(n);
  if (!Number.isFinite(v)) return "";
  let unit = "GB";
  if (v >= 1024) { v /= 1024; unit = "TB"; }
  const s = (Math.round(v * 10) / 10).toFixed(1).replace(/\.0$/, "").replace(".", ",");
  return `${s} ${unit}`;
}

/** Giây còn lại → "còn khoảng 48 phút"; không biết thì chuỗi rỗng. */
export function fmtEta(s) {
  if (s == null || !Number.isFinite(Number(s)) || s < 0) return "";
  if (s < 60) return "còn dưới 1 phút";
  const m = Math.round(s / 60);
  if (m < 60) return `còn khoảng ${m} phút`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `còn khoảng ${h} giờ ${r} phút` : `còn khoảng ${h} giờ`;
}

/** Bytes/giây → "22 MB/s". */
export function fmtSpeed(bps) {
  const v = Number(bps);
  if (!Number.isFinite(v) || v <= 0) return "";
  return v >= 2 ** 20 ? `${Math.round(v / 2 ** 20)} MB/s` : `${Math.max(1, Math.round(v / 1024))} KB/s`;
}

/** Chữ trạng thái một dòng hàng đợi: Xong / Dùng lại / Đang tải / Đang cài / Lỗi / Chờ. */
export function rowLabel(item) {
  switch ((item || {}).status) {
    case "done": return "Xong";
    case "reuse": return "Dùng lại";
    case "error": return "Lỗi";
    case "run": return item.kind === "model" || item.done_gb > 0 ? "Đang tải" : "Đang cài";
    default: return "Chờ";
  }
}

/** Cảnh báo áp lên một nhóm (cảnh báo ổ đĩa có `groups`: hiện trên mọi nhóm của ổ đó). */
export function warningsFor(group, warnings) {
  return (warnings || []).filter((w) => w.group === group || (w.groups || []).includes(group));
}

/** Nhãn thẻ phần cứng theo các check cùng nhóm: Không đạt (block) > Cảnh báo (warn) > Đạt. */
export function hwTone(checks, groups) {
  const mine = (checks || []).filter((c) => groups.includes(c.group));
  if (mine.some((c) => c.level === "block")) return { cls: "bad", label: "Không đạt" };
  if (mine.some((c) => c.level === "warn")) return { cls: "warn", label: "Cảnh báo" };
  return { cls: "ok", label: "Đạt" };
}

/** Nút Tiếp mở được chưa. state: {probed, hw, warnings, agreed}. */
export function canNext(step, state = {}) {
  const st = state || {};
  switch (Number(step)) {
    case 1: return !!st.probed && !(st.hw || []).some((c) => c.level === "block");
    case 2: return !(st.warnings || []).some((w) => w.level === "block");
    case 3: return !!st.agreed;
    default: return false;
  }
}

/** Chặn chạy chồng: gọi run(fn) khi lần trước chưa xong thì bỏ qua (trả về false). */
export function makeGuard() {
  let busy = false;
  return {
    get busy() { return busy; },
    async run(fn) {
      if (busy) return false;
      busy = true;
      try { await fn(); } finally { busy = false; }
      return true;
    },
  };
}

/** Bước 2: mỗi nhóm lấy chỗ đang dùng (nếu thư mục có thật) thay vì gợi ý mới, để máy đang chạy không bị dời dữ liệu. */
export function initialChoice(suggest, current, comfy) {
  return { ...(suggest || {}), ...(current || {}), comfy };
}

/** Nút "Render thử" chỉ hiện khi app đã chạy với chỗ cài đã đủ lúc mở màn (không cần cài) và có video mẫu. */
export function canTestRender({ launchNeeded, sample } = {}) {
  return !launchNeeded && !!sample;
}
