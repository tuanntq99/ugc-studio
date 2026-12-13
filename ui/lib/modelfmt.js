/** Định dạng cho màn Kiểm tra máy (Cấu hình máy, Quản lý model). Thuần, không DOM; escape HTML nằm ở màn hình. */
import { fmtNum } from "../format.js";

// [đơn vị, hệ số, số chữ số thập phân] — hệ thập phân như ổ đĩa báo.
const UNITS = [["B", 1, 0], ["KB", 1e3, 0], ["MB", 1e6, 0], ["GB", 1e9, 1], ["TB", 1e12, 1]];

function unitFor(n) {
  let i = 0;
  while (i < UNITS.length - 1 && n >= UNITS[i + 1][1]) i++;
  // Làm tròn chạm 1000 (vd 999,6 MB) thì lên đơn vị kế.
  while (i < UNITS.length - 1 && Number((n / UNITS[i][1]).toFixed(UNITS[i][2])) >= 1000) i++;
  return UNITS[i];
}

function inUnit(n, u) { return fmtNum(n / u[1], u[2]); }

function num(v) { const n = Number(v); return Number.isFinite(n) && n > 0 ? n : 0; }

/** Số byte → "16,6 GB", "233 MB", "0 B". */
export function fmtBytes(n) {
  const v = num(n);
  if (!v) return "0 B";
  const u = unitFor(v);
  return `${inUnit(v, u)} ${u[0]}`;
}

/** Số GB (từ hw.probe) → "15,9 GB" / "932 GB"; thiếu → "". */
export function fmtGb(n) {
  if (n == null || n === "") return "";
  const v = Number(n);
  if (!Number.isFinite(v)) return "";
  return v >= 100 ? `${fmtNum(Math.round(v))} GB` : `${fmtNum(v, 1)} GB`;
}

/** Dòng tiến độ tải: "3,2 / 16,6 GB · 42 MB/s". */
export function dlLine(dl) {
  if (!dl) return "";
  const done = num(dl.done), total = num(dl.total), bps = num(dl.bps);
  let s;
  if (total) { const u = unitFor(total); s = `${inUnit(done, u)} / ${inUnit(total, u)} ${u[0]}`; }
  else s = done ? fmtBytes(done) : "Đang chuẩn bị…";
  return bps ? `${s} · ${fmtBytes(bps)}/s` : s;
}

/** Phần trăm tải 0..100 (số nguyên). */
export function dlPct(dl) {
  if (!dl) return 0;
  const done = num(dl.done), total = num(dl.total);
  return total ? Math.min(100, Math.floor((done / total) * 100)) : 0;
}

const STATE = {
  installed: { cls: "ok", label: "Đã có" },
  partial: { cls: "warn", label: "Thiếu một phần" },
  missing: { cls: "", label: "Chưa có" },
  cli: { cls: "", label: "Qua Claude CLI" },
};

export function stateChip(m) {
  return { ...(STATE[m && m.state] || { cls: "", label: "Không rõ" }) };
}

/** {cls, label, note}: note là fit_note khi vượt sức máy (để riêng cho chip gọn). */
export function fitChip(m) {
  if (m && m.fits) return { cls: "ok", label: "Hợp máy", note: "" };
  return { cls: "warn", label: "Vượt sức máy", note: (m && m.fit_note) || "" };
}

export function licenseChip(m) {
  const c = m ? m.commercial : undefined;
  const lic = m && m.license ? String(m.license) : "";
  if (c === false) return { cls: "bad", label: "Cấm thương mại" };
  if (c === "?" || !lic || lic === "?") return { cls: "warn", label: "Chưa rõ giấy phép" };
  return { cls: "", label: lic };
}

const GRADE = {
  ok: { cls: "ok", label: "Khuyến nghị" },
  min: { cls: "warn", label: "Tối thiểu" },
  low: { cls: "bad", label: "Thấp" },
};

/** Mức máy → chip; mức lạ/thiếu → null (màn hình không vẽ chip). */
export function gradeChip(level) {
  return GRADE[level] ? { ...GRADE[level] } : null;
}

/**
 * Gom model theo nhóm: nhóm theo thứ tự `groups` (chuỗi hoặc {id, name|label|title, note}),
 * model trong nhóm theo `rank` tăng dần, model không thuộc nhóm nào vào "Khác" cuối. Bỏ nhóm rỗng.
 */
export function groupModels(groups, models) {
  const out = [];
  const byId = new Map();
  for (const g of Array.isArray(groups) ? groups : []) {
    const obj = g && typeof g === "object";
    const id = obj ? (g.id ?? g.name) : g;
    if (id == null || byId.has(id)) continue;
    const e = { id, name: obj ? String(g.name || g.label || g.title || id) : String(g), note: obj ? g.note || "" : "", models: [] };
    byId.set(id, e);
    out.push(e);
  }
  let other = null;
  for (const m of Array.isArray(models) ? models : []) {
    let e = byId.get(m.group);
    if (!e) { other = other || { id: "_other", name: "Khác", note: "", models: [] }; e = other; }
    e.models.push(m);
  }
  if (other) out.push(other);
  const rk = (m) => (m.rank == null || !Number.isFinite(Number(m.rank)) ? Infinity : Number(m.rank));
  for (const e of out) e.models.sort((a, b) => rk(a) - rk(b));
  return out.filter((e) => e.models.length);
}

export function canDownload(m) { return !!(m && m.downloadable && m.state !== "installed" && !m.dl); }
export function canRemove(m) { return !!(m && m.removable && !m.dl); }
/** "Chưa có nguồn tải": chưa có, không tải được, và không phải do cấm thương mại (chip giấy phép đã nói). */
export function noSource(m) { return !!(m && m.state === "missing" && !m.downloadable && m.commercial !== false); }
export function anyDownloading(models) { return Array.isArray(models) && models.some((m) => m && m.dl); }

/** Chuẩn máy (standard.min / standard.rec): chuỗi giữ nguyên, object lấy VRAM / RAM / NVMe. */
export function stdText(x) {
  if (x == null) return "";
  if (typeof x !== "object") return String(x);
  const part = (label, v) => (v == null ? null : typeof v === "number" ? `${label} ${fmtNum(v)} GB` : `${label} ${v}`);
  return [
    part("VRAM", x.vram_gb ?? x.vram),
    part("RAM", x.ram_gb ?? x.ram),
    part("NVMe trống", x.nvme_free_gb ?? x.nvme_gb ?? x.nvme),
  ].filter(Boolean).join(" · ");
}
