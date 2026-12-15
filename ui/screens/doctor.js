import { esc } from "../esc.js";
import { copyText } from "../lib/dom.js";
import * as F from "../lib/modelfmt.js";
import { splitDoctorChecks } from "../lib/uxfmt.js";

/** Map from level to chip class and display label. */
const STATUS_MAP = {
  ok_ok: { cls: "ok", label: "Đạt" },
  bad_ok: { cls: "bad", label: "Thiếu / Lỗi" },
  warn_ok: { cls: "warn", label: "Cảnh báo" },
};

function statusChip(check) {
  const key = `${check.ok ? "ok" : check.level}_ok`;
  const { cls, label } = STATUS_MAP[key] || { cls: "bad", label: "Lỗi" };
  return `<span class="chip ${cls}">${label}</span>`;
}

/** If fix contains a CLI command or is for claude_auth when not ok, show a copyable block. */
function fixBlock(check) {
  if (!check.fix || check.ok) return "";
  const isCliCommand = check.fix.includes("`") || (check.id === "claude_auth" && !check.ok);
  if (!isCliCommand) {
    return `<p class="faint">${esc(check.fix)}</p>`;
  }
  // Extract command from backticks if present, otherwise use the whole fix text
  const cmdMatch = check.fix.match(/`([^`]+)`/);
  const command = cmdMatch ? cmdMatch[1] : "claude auth login";
  return `<div class="col" style="gap:8px"><p class="faint">${esc(check.fix)}</p>
    <div class="row" style="gap:8px"><code class="mono" style="flex:1;padding:8px 12px;background:var(--code);border-radius:8px">${esc(command)}</code>
    <button type="button" class="btn-sm" data-cmd="${esc(command)}">Chép</button></div></div>`;
}

function checkItem(c) {
  return `<div class="card col"><div class="row">${statusChip(c)}<h3 class="grow">${esc(c.label)}</h3></div>${fixBlock(c)}</div>`;
}

/** Gọi API an toàn: thiếu hàm hoặc ném lỗi → {error} như mọi lỗi khác, màn hình không vỡ. */
async function call(ctx, name, ...args) {
  const fn = ctx.api && ctx.api[name];
  if (typeof fn !== "function") return { error: { kind: "missing", message: "Bản này chưa hỗ trợ chức năng này." } };
  try {
    const r = await fn.apply(ctx.api, args);
    return r || {};
  } catch (_) {
    return { error: { kind: "internal", message: "Có lỗi khi gọi ứng dụng. Xem nhật ký để biết thêm." } };
  }
}

function chip(c) {
  return c ? `<span class="chip ${esc(c.cls || "")}">${esc(c.label)}</span>` : "";
}

function list(v) {
  if (Array.isArray(v)) return v.filter((x) => x != null && x !== "").map(String).join(", ");
  return v == null ? "" : String(v);
}

/* ---------- Cấu hình máy ---------- */

function hwRow(label, valueHtml, level) {
  return `<div class="row" style="gap:12px;align-items:flex-start"><span style="min-width:72px;font-weight:700">${esc(label)}</span><div class="grow">${valueHtml}</div>${chip(F.gradeChip(level))}</div>`;
}

function machineBody(r) {
  if (r.error) return `<div class="alert">${esc(r.error.message)}</div>`;
  const info = r.info || {}, grade = r.grade || {}, std = r.standard || {};
  const gpu = info.gpu
    ? `${esc(info.gpu.name || "GPU")}${info.gpu.vram_gb != null ? ` · ${esc(F.fmtGb(info.gpu.vram_gb))} VRAM` : ""}`
    : `<span class="muted">Không thấy GPU</span>`;
  const ram = info.ram_gb != null ? esc(F.fmtGb(info.ram_gb)) : `<span class="muted">Không rõ</span>`;
  const disks = Array.isArray(info.disks) && info.disks.length
    ? info.disks.map((d) => `<div>${esc(d.letter || "?")}: ${esc(d.kind || "?")} · trống ${esc(F.fmtGb(d.free_gb) || "?")} / ${esc(F.fmtGb(d.total_gb) || "?")}</div>`).join("")
    : `<span class="muted">Không đọc được ổ đĩa</span>`;
  const rows = [hwRow("GPU", gpu, grade.gpu), hwRow("RAM", ram, grade.ram)];
  if (info.cpu) rows.push(hwRow("CPU", esc(info.cpu), null));
  rows.push(hwRow("Ổ đĩa", disks, grade.nvme));
  const min = F.stdText(std.min), rec = F.stdText(std.rec);
  const stdLine = min || rec
    ? `<p class="faint">${min ? `Tối thiểu: ${esc(min)}` : ""}${min && rec ? " · " : ""}${rec ? `Khuyến nghị: ${esc(rec)}` : ""}</p>`
    : "";
  return `<div class="col" style="gap:8px">${rows.join("")}${stdLine}</div>`;
}

/* ---------- Quản lý model ---------- */

function btn(act, m, label, cls = "btn-sm") {
  const key = `${act}:${m.id}`;
  return `<button type="button" class="${cls}" data-act="${act}" data-id="${esc(m.id)}" data-key="${esc(key)}" aria-label="${esc(`${label} ${m.name || m.id}`)}">${esc(label)}</button>`;
}

function modelActions(m) {
  if (m.dl) {
    const pct = F.dlPct(m.dl);
    const name = m.name || m.id;
    return `<div class="col" style="gap:6px;min-width:220px">
      <div role="progressbar" aria-label="${esc(`Tiến độ tải ${name}`)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" style="height:8px;background:var(--track);border-radius:999px;overflow:hidden"><div style="height:100%;width:${pct}%;background:var(--pri)"></div></div>
      <div class="row" style="gap:8px"><span class="faint grow">${esc(F.dlLine(m.dl))}</span>${btn("cancel", m, "Hủy")}</div></div>`;
  }
  const out = [];
  if (F.canDownload(m)) out.push(btn("dl", m, m.state === "partial" ? "Tải tiếp" : "Tải"));
  else if (F.noSource(m)) out.push(`<span class="chip">Chưa có nguồn tải</span>`);
  if (F.canRemove(m)) out.push(btn("rm", m, "Gỡ", "btn-ghost"));
  return out.length ? `<div class="row" style="gap:8px">${out.join("")}</div>` : "";
}

function modelRow(m) {
  const fit = m.state === "cli" ? null : F.fitChip(m);
  const chips = [chip(F.stateChip(m)), fit ? chip(fit) : "", chip(F.licenseChip(m))];
  if (m.reuses_voicestudio) chips.push(`<span class="chip">Dùng chung VoiceStudio</span>`);
  let size = "";
  if (m.total_bytes) size = F.fmtBytes(m.total_bytes);
  if (m.state === "partial" && m.missing_bytes) size += `${size ? " · " : ""}còn thiếu ${F.fmtBytes(m.missing_bytes)}`;
  const lines = [];
  const used = list(m.used_by);
  if (used) lines.push(`Dùng cho: ${used}`);
  const req = list(m.requires);
  if (req) lines.push(`Cần kèm: ${req}`);
  if (m.note) lines.push(String(m.note));
  if (m.shared_note) lines.push(String(m.shared_note));
  if (fit && fit.note) lines.push(fit.note);
  return `<div class="card flat col" style="gap:6px">
    <div class="row" style="gap:12px;align-items:flex-start;flex-wrap:wrap">
      <div class="col grow" style="gap:6px">
        <div class="row" style="gap:8px;flex-wrap:wrap"><h4>${esc(m.name || m.id)}</h4>${size ? `<span class="faint">${esc(size)}</span>` : ""}</div>
        <div class="row" style="gap:6px;flex-wrap:wrap">${chips.join("")}</div>
        ${lines.map((t) => `<p class="faint">${esc(t)}</p>`).join("")}
      </div>
      ${modelActions(m)}
    </div></div>`;
}

function groupBlock(g) {
  return `<div class="col" style="gap:8px"><h3>${esc(g.name)}</h3>${g.note ? `<p class="faint">${esc(g.note)}</p>` : ""}${g.models.map(modelRow).join("")}</div>`;
}

/** Hộp thoại xác nhận: giữ focus bên trong, Esc đóng, focus đầu tiên vào nút Hủy. */
function dialog({ title, bodyHtml, okLabel, okDisabled = false }) {
  return new Promise((resolve) => {
    const prev = document.activeElement;
    const ov = document.createElement("div");
    ov.style.cssText = "position:fixed;inset:0;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;z-index:1000;padding:24px";
    ov.innerHTML = `<div class="card col" role="dialog" aria-modal="true" aria-labelledby="dlg-h" style="max-width:640px;width:100%;max-height:85vh;overflow:auto;gap:12px">
      <h2 id="dlg-h">${esc(title)}</h2>${bodyHtml}
      <div class="row" style="justify-content:flex-end;gap:8px"><button type="button" class="btn-ghost" data-r="0">Hủy</button><button type="button" class="btn" data-r="1"${okDisabled ? " disabled" : ""}>${esc(okLabel)}</button></div></div>`;
    function close(v) {
      document.removeEventListener("keydown", onKey, true);
      ov.remove();
      if (prev && prev.isConnected && typeof prev.focus === "function") prev.focus();
      resolve(v);
    }
    function onKey(e) {
      if (e.key === "Escape") { e.preventDefault(); close(false); return; }
      if (e.key !== "Tab") return;
      const f = [...ov.querySelectorAll("button:not([disabled])")];
      if (!f.length) return;
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && (i === -1 || i === f.length - 1)) { e.preventDefault(); f[0].focus(); }
    }
    ov.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-r]");
      if (b) close(b.dataset.r === "1");
      else if (e.target === ov) close(false);
    });
    document.addEventListener("keydown", onKey, true);
    document.body.appendChild(ov);
    ov.querySelector('[data-r="0"]').focus();
  });
}

function removeBody(plan) {
  const files = Array.isArray(plan.files) ? plan.files : [];
  const keep = Array.isArray(plan.keep) ? plan.keep : [];
  const warn = Array.isArray(plan.warn) ? plan.warn : [];
  const total = plan.total_bytes ?? files.reduce((s, f) => s + (Number(f.bytes) || 0), 0);
  const parts = [];
  parts.push(files.length
    ? `<p>Xóa vĩnh viễn ${files.length} file, giải phóng ${esc(F.fmtBytes(total))}. File không vào Thùng rác.</p>`
    : `<p>Không có file nào để xóa.</p>`);
  for (const w of warn) parts.push(`<div class="card flat" style="background:var(--warnbg);color:var(--warnfg)">${esc(w)}</div>`);
  if (files.length) {
    parts.push(`<ul class="mono" style="font-size:12px;margin:0;padding-left:18px;word-break:break-all">${files.map((f) => `<li>${esc(f.path)} — ${esc(F.fmtBytes(f.bytes))}</li>`).join("")}</ul>`);
  }
  if (keep.length) {
    parts.push(`<h3>Giữ lại</h3><ul class="mono" style="font-size:12px;margin:0;padding-left:18px;word-break:break-all">${keep.map((k) => `<li>${esc(k.path)}${k.reason ? ` — ${esc(k.reason)}` : ""}</li>`).join("")}</ul>`);
  }
  return { html: parts.join(""), empty: !files.length };
}

function modelsBox(ctx, box) {
  const body = box.querySelector("#models-body");
  const errEl = box.querySelector("#models-err");
  let data = null, timer = null, loading = false, lastHtml = "";
  const busy = new Set();
  const jobs = new Map(); // job id → tên model, để báo khi xong / lỗi / hủy
  const alive = () => box.isConnected;
  const findModel = (id) => (data && Array.isArray(data.models) ? data.models.find((x) => x.id === id) : null);

  function draw() {
    const groups = F.groupModels(data.groups, data.models);
    const html = groups.length ? groups.map(groupBlock).join("") : `<p class="muted">Chưa có model nào trong danh mục.</p>`;
    const busyKey = [...busy].sort().join("|");
    if (html + busyKey === lastHtml) return;
    lastHtml = html + busyKey;
    const ae = document.activeElement;
    const key = ae && body.contains(ae) ? ae.dataset.key : null;
    const fid = key ? ae.dataset.id : null;
    body.innerHTML = html;
    for (const k of busy) { const b = body.querySelector(`[data-key="${CSS.escape(k)}"]`); if (b) b.disabled = true; }
    if (key) {
      const t = body.querySelector(`[data-key="${CSS.escape(key)}"]:not([disabled])`) || body.querySelector(`button[data-id="${CSS.escape(fid)}"]:not([disabled])`);
      if (t) t.focus();
    }
  }

  async function checkJobs() {
    for (const [jid, name] of [...jobs]) {
      const s = await call(ctx, "job_status", jid);
      const st = s.state;
      if (st !== "done" && st !== "error" && st !== "cancelled") continue;
      jobs.delete(jid);
      if (!alive()) continue;
      if (st === "done") ctx.toast(`Đã tải xong ${name}`);
      else if (st === "cancelled") ctx.toast(`Đã hủy tải ${name}`);
      else if (!(s.error && s.error.kind === "unknown_job")) ctx.toast(`Tải ${name} lỗi: ${(s.error && s.error.message) || "không rõ"}`);
    }
  }

  async function load() {
    clearTimeout(timer); timer = null;
    if (!alive() || loading) return;
    loading = true;
    try {
      await checkJobs();
      const r = await call(ctx, "models_list");
      if (!alive()) return;
      if (r.error) {
        if (data) errEl.innerHTML = `<div class="alert">${esc(r.error.message)}</div>`;
        else body.innerHTML = `<div class="alert">${esc(r.error.message)}</div>`;
      } else {
        errEl.innerHTML = "";
        data = r;
        for (const m of data.models || []) if (m.dl && m.dl.job && !jobs.has(m.dl.job)) jobs.set(m.dl.job, m.name || m.id);
        draw();
      }
    } finally {
      loading = false;
    }
    if (alive() && (F.anyDownloading(data && data.models) || jobs.size)) timer = setTimeout(load, 1000);
  }

  async function doDownload(m) {
    const name = m.name || m.id;
    const need = m.missing_bytes || m.total_bytes;
    const lic = F.licenseChip(m);
    const parts = [`<p>${need ? `Cần tải thêm ${esc(F.fmtBytes(need))}.` : "Tải model về máy."}</p>`,
      `<p class="faint">Giấy phép: ${esc(lic.label)}</p>`];
    const src = m.source || m.repo;
    if (src) parts.push(`<p class="faint">Nguồn: <span class="mono">${esc(src)}</span></p>`);
    if (m.commercial === false) parts.push(`<div class="card flat" style="background:var(--badbg);color:var(--badfg)">Model này cấm dùng thương mại. Không dùng cho video bán hàng.</div>`);
    else if (lic.cls === "warn") parts.push(`<div class="card flat" style="background:var(--warnbg);color:var(--warnfg)">Chưa rõ giấy phép. Kiểm tra trước khi dùng cho video bán hàng.</div>`);
    if (!m.fits) parts.push(`<div class="card flat" style="background:var(--warnbg);color:var(--warnfg)">Vượt sức máy${m.fit_note ? `: ${esc(m.fit_note)}` : "."}</div>`);
    if (!(await dialog({ title: `Tải ${name}?`, bodyHtml: parts.join(""), okLabel: "Tải" }))) return;
    const r = await call(ctx, "model_download", m.id);
    if (r.error) { ctx.toast(r.error.message); return; }
    if (r.job) jobs.set(r.job, name);
  }

  async function doCancel(m) {
    const jid = m.dl && m.dl.job;
    if (!jid) return;
    const r = await call(ctx, "job_cancel", jid);
    if (r.error) ctx.toast(r.error.message);
  }

  async function doRemove(m) {
    const name = m.name || m.id;
    const plan = await call(ctx, "model_remove_plan", m.id);
    if (plan.error) { ctx.toast(plan.error.message); return; }
    const b = removeBody(plan);
    if (!(await dialog({ title: `Gỡ ${name}?`, bodyHtml: b.html, okLabel: "Xóa vĩnh viễn", okDisabled: b.empty }))) return;
    const r = await call(ctx, "model_remove", m.id, plan.token);
    if (r.error) { ctx.toast(r.error.message); return; }
    const freed = r.freed_bytes ?? plan.total_bytes;
    ctx.toast(freed ? `Đã gỡ ${name}, giải phóng ${F.fmtBytes(freed)}` : `Đã gỡ ${name}`);
  }

  body.addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-act]");
    if (!b || b.disabled) return;
    const m = findModel(b.dataset.id);
    if (!m) return;
    const key = b.dataset.key;
    busy.add(key); b.disabled = true;
    try {
      if (b.dataset.act === "dl") await doDownload(m);
      else if (b.dataset.act === "cancel") await doCancel(m);
      else if (b.dataset.act === "rm") await doRemove(m);
    } finally {
      busy.delete(key);
      lastHtml = "";
      if (alive()) {
        const nb = body.querySelector(`[data-key="${CSS.escape(key)}"]`);
        if (nb) nb.disabled = false;
        await load();
      }
    }
  });

  return { load };
}

/* ---------- Màn hình ---------- */

function updateBadge(ctx, n) {
  ctx.doctorBadge = n;
  const doctorNav = document.querySelector(".nav.doctor");
  if (!doctorNav) return;
  const extra = doctorNav.querySelector(".badge");
  if (extra) extra.remove();
  if (n) {
    const badge = document.createElement("span");
    badge.className = "chip warn badge";
    badge.setAttribute("aria-label", `${n} mục cần xử lý`);
    badge.textContent = String(n);
    doctorNav.appendChild(badge);
  }
}

export async function render(ctx, el) {
  el.innerHTML = `<div class="page"><h1>Kiểm tra máy</h1><div class="col">
    <section class="card col" aria-labelledby="stat-h">
      <div class="row"><h2 id="stat-h" class="grow">Trạng thái</h2>
      <a class="btn-ghost" href="#setup" id="open-setup">Mở Cài đặt lần đầu</a>
      <button type="button" class="btn-ghost" id="recheck">Kiểm tra lại</button></div>
      <div id="stat-sum" role="status" class="muted">Đang kiểm tra...</div>
    </section>
    <section class="card col" aria-labelledby="hw-h"><h2 id="hw-h">Cấu hình máy</h2><div id="hw-body" class="muted">Đang đọc...</div></section>
    <div id="checks" class="col"></div>
    <section class="card col" id="models" aria-labelledby="model-h">
      <h2 id="model-h">Quản lý model</h2>
      <p class="faint">Mỗi nhóm xếp từ mạnh đến yếu.</p>
      <div id="models-err"></div>
      <div id="models-body" class="col" style="gap:16px"><p class="muted">Đang đọc...</p></div>
    </section>
  </div></div>`;
  const sum = el.querySelector("#stat-sum");
  const checksEl = el.querySelector("#checks");
  const hwBody = el.querySelector("#hw-body");
  const recheck = el.querySelector("#recheck");
  const models = modelsBox(ctx, el.querySelector("#models"));

  checksEl.addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-cmd]");
    if (!b) return;
    const code = b.parentElement && b.parentElement.querySelector("code");
    if (await copyText(b.getAttribute("data-cmd"), code)) {
      const orig = b.textContent;
      b.textContent = "Đã chép";
      setTimeout(() => { b.textContent = orig; }, 2000);
    } else {
      ctx.toast("Không thể chép, hãy chọn và chép thủ công");
    }
  });

  async function refreshChecks() {
    const r = await call(ctx, "doctor");
    if (!el.isConnected) return;
    if (r.error) {
      sum.textContent = "";
      checksEl.innerHTML = `<div class="alert">${esc(r.error.message)}</div>`;
      return;
    }
    const checks = r.checks || [];
    const { attention, passed } = splitDoctorChecks(checks);
    const bad = attention.length;
    updateBadge(ctx, bad);
    sum.textContent = bad ? `${bad} mục cần xử lý` : "Tất cả đều đạt";
    const okBlock = passed.length
      ? `<div class="card col" style="gap:10px">
          <div class="row"><span class="chip ok">Đạt (${passed.length}/${checks.length})</span><h3 class="grow">Thành phần sẵn sàng</h3></div>
          <div class="doc-ok-grid">${passed.map((c) => `<div class="doc-ok-item"><span class="chip ok">✓</span><span>${esc(c.label)}</span></div>`).join("")}</div>
        </div>`
      : "";
    checksEl.innerHTML = attention.map(checkItem).join("") + okBlock;
  }

  async function refreshMachine() {
    const r = await call(ctx, "machine_info");
    if (!el.isConnected) return;
    hwBody.classList.remove("muted");
    hwBody.innerHTML = machineBody(r);
  }

  async function refresh() {
    recheck.disabled = true;
    sum.textContent = "Đang kiểm tra...";
    try {
      await Promise.all([refreshChecks(), refreshMachine(), models.load()]);
    } finally {
      if (recheck.isConnected) recheck.disabled = false;
    }
  }

  recheck.addEventListener("click", refresh);
  await refresh();
}
