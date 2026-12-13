import { h } from "../lib/dom.js";
import { ico } from "../icons.js";
import { fmtGB, fmtEta, fmtSpeed, rowLabel, canNext, warningsFor, hwTone, makeGuard, initialChoice, canTestRender } from "../lib/setupfmt.js";

const STEPS = ["Kiểm máy", "Chọn chỗ cài", "Giấy phép", "Tải và cài"];
const GROUP_LABEL = { models: "Model AI", runtime: "Runtime", data: "Dữ liệu", tmp: "Thư mục tạm" };
const COMM = { yes: ["ok", "Có"], check: ["warn", "Kiểm lại"], no: ["bad", "Không"] };
const FOUND_TXT = { reuse: ["ok", "Dùng lại"], missing: ["warn", "Thiếu"], old: ["warn", "Cần xử lý"], update: ["warn", "Có bản mới"] };

/** Gọi API an toàn: thiếu hàm hoặc ném lỗi → {error}, màn không vỡ. */
async function call(ctx, name, ...args) {
  const fn = ctx.api && ctx.api[name];
  if (typeof fn !== "function") return { error: { kind: "missing", message: "Bản này chưa hỗ trợ chức năng này." } };
  try { return (await fn.apply(ctx.api, args)) || {}; } catch (_) {
    return { error: { kind: "internal", message: "Có lỗi khi gọi ứng dụng. Xem nhật ký để biết thêm." } };
  }
}

const chip = (cls, text) => h("span", { class: `chip ${cls}` }, text);
const alertBox = (text, level = "bad") => h("div", { class: level === "warn" ? "alert warn" : "alert", role: "alert" }, text);

export async function render(ctx, el) {
  const S = {
    step: 1, probed: false, hw: [], info: null, comfy: null, found: [], probeErr: null,
    disks: [], choice: {}, sug: {}, reasons: {}, needGb: {}, warnings: [],
    lic: [], extras: new Set(), agreed: false,
    prog: null, startErr: null, testMsg: "", timer: null, seq: 0, yamlNeeded: false, launchNeeded: true, sample: false,
  };
  const alive = () => el.isConnected;
  const stop = () => { if (S.timer) { clearInterval(S.timer); S.timer = null; } };

  const page = h("div", { class: "page", style: "flex:1;width:100%" });
  const side = h("ol", { class: "steps", "aria-label": "Các bước", style: "flex-direction:column;gap:6px" });
  const body = h("section", { class: "col", "aria-label": "Nội dung bước" });
  const back = h("button", { type: "button", class: "btn-ghost" }, "← Quay lại");
  const note = h("span", { class: "note" });
  const next = h("button", { type: "button", class: "btn" }, "Tiếp");
  page.append(
    h("h1", {}, "Cài đặt lần đầu"),
    h("div", { style: "display:grid;grid-template-columns:200px minmax(0,1fr);gap:24px;align-items:start" }, side, body));
  el.replaceChildren(h("div", { style: "display:flex;flex-direction:column;min-height:100%" }, page,
    h("div", { class: "bottombar" }, back, note, next)));

  function paintSide() {
    side.replaceChildren(...STEPS.map((name, i) => {
      const n = i + 1, cur = n === S.step, done = n < S.step;
      const li = h("li", { class: done ? "done" : "" }, h("span", { class: "dot" }, done ? h("span", { innerHTML: ico("check", 14) }) : String(n)), name);
      if (cur) li.setAttribute("aria-current", "step");
      return li;
    }));
  }

  function paintFooter() {
    back.disabled = S.step === 4 && !!S.prog;
    next.hidden = S.step === 4;
    next.textContent = S.step === 3 ? "Bắt đầu tải" : "Tiếp";
    next.disabled = S.step === 4 ? true : !canNext(S.step, { probed: S.probed, hw: S.hw, warnings: S.warnings, agreed: S.agreed });
    note.textContent = S.step === 2 && S.warnings.some((w) => w.level === "block") ? "Có ổ không đủ chỗ: đổi chỗ cài để tiếp tục." : "";
  }

  function paint() {
    paintSide();
    body.replaceChildren(...[viewProbe, viewPlaces, viewLicense, viewInstall][S.step - 1]());
    paintFooter();
  }
  function go(n) { S.step = n; stop(); paint(); if (n === 4) pollProgress(); }

  back.addEventListener("click", () => { if (S.step === 1) ctx.go("#home"); else go(S.step - 1); });
  next.addEventListener("click", async () => {
    if (S.step === 1) { go(2); if (Object.keys(S.sug).length) recheck(); else await loadPlaces(); return; }   // đổi chế độ ComfyUI ở bước 1 thì kiểm lại yaml
    if (S.step === 2) {
      clearTimeout(deb);                       // vừa gõ xong mà bấm Tiếp: kiểm ngay, không chờ debounce
      const had = S.yamlNeeded;
      await recheck();
      if (!alive() || next.disabled || (S.yamlNeeded && !had)) return;   // vừa hiện ô đồng ý yaml: ở lại cho người dùng thấy
      go(3); await loadLicenses(); return;
    }
    if (S.step === 3) await startInstall();
  });

  // ---- Bước 1 ----
  async function probe() {
    S.probed = false; S.probeErr = null; paint();
    const r = await call(ctx, "setup_probe");
    if (r.error) { S.probeErr = r.error.message; paint(); return; }
    const st = await ctx.poll(r.job, { host: body, label: "Đang kiểm máy…" });
    if (!alive()) return;
    if (st.state !== "done") { S.probeErr = (st.error && st.error.message) || "Không kiểm được máy."; paint(); return; }
    const d = st.result || {};
    Object.assign(S, { hw: d.hw || [], info: d.info || null, comfy: d.comfy || null, found: d.found || [], probed: true });
    paint();
  }

  function hwCard(title, groups, text) {
    const t = hwTone(S.hw, groups);
    const msgs = S.hw.filter((c) => groups.includes(c.group)).map((c) => h("p", { class: "faint", style: "margin:4px 0 0" }, c.text));
    return h("div", { class: "card col", style: "gap:4px" },
      h("div", { class: "row" }, h("h3", { class: "grow" }, title), chip(t.cls, t.label)), h("div", {}, text), ...msgs);
  }

  function comfyBlock() {
    const c = S.comfy, wrap = h("div", { class: "col", style: "gap:8px" });
    const btns = h("div", { class: "row wrap", style: "gap:8px" });
    if (!c) {
      wrap.append(h("p", { class: "muted", style: "margin:0" }, "App sẽ cài bản ComfyUI riêng."), btns);
      btns.append(h("button", { type: "button", class: "btn-ghost btn-sm", onclick: async () => {
        const p = await call(ctx, "pick_folder");
        if (!p.path) return;
        const r = await call(ctx, "setup_comfy_dir", p.path);
        if (r.error) { ctx.toast(r.error.message); return; }
        probe();
      } }, "Chỉ thư mục ComfyUI…"));
      return wrap;
    }
    if (c.update_to) {
      wrap.append(h("p", { class: "muted", style: "margin:0" }, `Có bản ComfyUI đã kiểm cho app này (${c.update_to}).`), btns);
      btns.append(h("button", { type: "button", class: "btn-sm", onclick: async () => {
        const r = await call(ctx, "comfy_update");
        if (r.error) { ctx.toast(r.error.message); return; }
        const st = await ctx.poll(r.job, { host: wrap, label: "Đang cập nhật ComfyUI…" });
        ctx.toast(st.state === "done" ? "Đã cập nhật ComfyUI" : (st.error && st.error.message) || "Cập nhật lỗi");
        if (alive()) probe();
      } }, "Cập nhật"));
    } else if (!c.ok) {
      const why = [c.too_old ? `ComfyUI ${c.version || "?"} quá cũ` : "", c.missing_nodes && c.missing_nodes.length ? `thiếu node: ${c.missing_nodes.join(", ")}` : ""].filter(Boolean).join("; ");
      wrap.append(alertBox(`${why}. App không tự cập nhật bản của bạn.`, "warn"), btns);
      btns.append(
        h("button", { type: "button", class: "btn-ghost btn-sm", onclick: () => ctx.dialog(
          `<div role="dialog" aria-labelledby="gd-h" class="card col" style="max-width:460px;width:calc(100% - 48px)"><h2 id="gd-h">Tự cập nhật ComfyUI</h2><p>Mở thư mục ComfyUI, chạy bản cập nhật của ComfyUI (hoặc cập nhật qua ComfyUI Manager), cài các node còn thiếu rồi bấm Kiểm tra lại.</p><div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="gd-x">Đóng</button></div></div>`)
          .querySelector("#gd-x").addEventListener("click", ctx.closeDialog) }, "Hướng dẫn tự cập nhật"),
        h("button", { type: "button", class: S.choice.comfy === "own" ? "btn btn-sm" : "btn-ghost btn-sm", "aria-pressed": String(S.choice.comfy === "own"),
          onclick: () => { S.choice.comfy = S.choice.comfy === "own" ? undefined : "own"; paint(); } }, "Cài bản riêng cho app"));
      if (S.choice.comfy === "own") wrap.append(h("p", { class: "faint", style: "margin:0" }, "App sẽ cài bản riêng, không đụng tới bản của bạn."));
    } else {
      wrap.append(h("p", { class: "muted", style: "margin:0" }, c.nodes_checked ? "Tương thích · dùng lại" : "Tương thích theo phiên bản · chưa kiểm được node (ComfyUI chưa chạy)"));
    }
    return wrap;
  }

  function viewProbe() {
    if (S.probeErr) return [alertBox(S.probeErr), h("button", { type: "button", class: "btn-ghost", onclick: probe }, "Kiểm tra lại")];
    if (!S.probed) return [h("div", { role: "status", class: "muted" }, "Đang kiểm máy…"), h("progress", { "aria-label": "Đang kiểm máy" })];
    const i = S.info || {}, g = i.gpu;
    const blocked = S.hw.some((c) => c.level === "block");
    const disks = (i.disks || []).map((d) => `${d.letter} ${d.kind || ""} ${fmtGB(d.free_gb)} trống`.replace("  ", " ")).join(" · ");
    const rows = S.found.map((f) => {
      const [cls, txt] = FOUND_TXT[f.state] || ["", f.state];
      return h("div", { class: "row" }, h("span", { class: "grow" }, f.label), chip(cls, txt));
    });
    return [
      h("div", { style: "display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px" },
        hwCard("GPU", ["gpu", "driver"], g ? `${g.name || "GPU"} · ${g.vram_gb != null ? fmtGB(g.vram_gb) : "?"}` : "Không thấy GPU NVIDIA"),
        hwCard("RAM", ["ram"], i.ram_gb != null ? fmtGB(i.ram_gb) : "Không đọc được"),
        h("div", { class: "card col", style: "gap:4px" }, h("h3", {}, "Ổ đĩa"), h("div", {}, disks || "Không đọc được"))),
      blocked ? alertBox("Máy này không render được.") : null,
      h("div", { class: "card col" }, h("h3", {}, "Đã có trên máy"), ...rows, comfyBlock()),
      h("div", { class: "row" }, h("button", { type: "button", class: "btn-ghost btn-sm", onclick: probe }, "Kiểm tra lại")),
    ].filter(Boolean);
  }

  // ---- Bước 2 ----
  async function loadPlaces() {
    if (Object.keys(S.sug).length) return;
    const r = await call(ctx, "setup_suggest");
    if (!alive()) return;
    if (r.error) { ctx.toast(r.error.message); return; }
    Object.assign(S, { disks: r.disks || [], sug: r.choice || {}, reasons: r.reasons || {}, needGb: r.need_gb || {}, warnings: r.warnings || [] });
    S.choice = initialChoice(r.choice, r.current, S.choice.comfy);   // máy đang chạy: giữ chỗ cũ, chỉ nhóm chưa có mới lấy gợi ý
    S.warnings = (r.warnings || []).concat([]);
    paint();
    recheck();
  }

  async function recheck() {
    const n = ++S.seq;
    const r = await call(ctx, "setup_check", S.choice);
    if (!alive() || n !== S.seq) return;
    if (r.error) { ctx.toast(r.error.message); return; }
    S.warnings = r.warnings || [];
    S.yamlNeeded = !!r.yaml_needed;
    if (!S.yamlNeeded) delete S.choice.yaml_consent;
    paint();
  }
  let deb = null;
  const later = () => { clearTimeout(deb); deb = setTimeout(recheck, 350); };

  function cLeft() {
    const c = S.disks.find((d) => String(d.letter).toUpperCase() === "C");
    if (!c) return "";
    const used = Object.keys(GROUP_LABEL).filter((g) => /^c:/i.test(S.choice[g] || "")).reduce((a, g) => a + (S.needGb[g] || 0), 0);
    return `Ổ C còn ${fmtGB(Math.max(c.free_gb - used, 0))} sau khi cài.`;
  }

  function viewPlaces() {
    if (!Object.keys(S.choice).length) return [h("div", { role: "status", class: "muted" }, "Đang tính gợi ý…")];
    const cards = S.disks.map((d) => h("div", { class: "card", style: "padding:10px 14px" }, `${d.letter}: ${d.kind || ""} · ${fmtGB(d.free_gb)} trống`));
    const rows = Object.keys(GROUP_LABEL).map((g) => {
      const need = S.needGb[g] ? ` ~${fmtGB(S.needGb[g])}` : "";
      const id = `pl-${g}`;
      const input = h("input", { id, type: "text", value: S.choice[g] || "", "aria-label": `Đường dẫn ${GROUP_LABEL[g]}`, class: "mono", style: "width:100%",
        oninput: (e) => { S.choice[g] = e.target.value; later(); } });
      const isSug = S.choice[g] === S.sug[g];
      const pick = h("button", { type: "button", class: "btn-ghost btn-sm", onclick: async () => {
        const p = await call(ctx, "pick_folder");
        if (p.path) { S.choice[g] = p.path; paint(); recheck(); }
      } }, "Đổi…");
      const ws = warningsFor(g, S.warnings).map((w) => h("div", { class: "col", style: "gap:4px" }, alertBox(w.text, w.level === "block" ? "bad" : "warn"),
        !isSug && S.sug[g] ? h("button", { type: "button", class: "btn-ghost btn-sm", onclick: () => { S.choice[g] = S.sug[g]; paint(); recheck(); } }, "Dùng gợi ý") : null));
      return h("div", { class: "card col", style: "gap:6px" },
        h("div", { class: "row wrap" }, h("label", { for: id, class: "grow" }, h("strong", {}, GROUP_LABEL[g]), need), isSug ? chip("ok", "Gợi ý") : null),
        h("div", { class: "row", style: "gap:8px" }, input, pick),
        h("p", { class: "faint", style: "margin:0" }, S.reasons[g] || ""), ...ws);
    });
    const yaml = S.yamlNeeded ? h("div", { class: "card col", style: "gap:6px" },
      h("label", { class: "row", style: "gap:8px" }, h("input", { type: "checkbox", checked: !!S.choice.yaml_consent,
        onchange: (e) => { if (e.target.checked) S.choice.yaml_consent = true; else delete S.choice.yaml_consent; paint(); } }),
        "Thêm thư mục model vào extra_model_paths.yaml của ComfyUI (có sao lưu .bak)"),
      S.choice.yaml_consent ? null : alertBox("ComfyUI của bạn sẽ không thấy model app tải nếu thư mục model không có trong extra_model_paths.yaml. Tick ô trên hoặc tự thêm đường dẫn vào file đó.", "warn")) : null;
    return [h("div", { class: "row wrap", style: "gap:8px" }, ...cards), ...rows, yaml, h("p", { class: "muted", role: "status" }, cLeft())].filter(Boolean);
  }

  // ---- Bước 3 ----
  async function loadLicenses() {
    const r = await call(ctx, "setup_licenses", [...S.extras]);
    if (!alive()) return;
    if (r.error) { ctx.toast(r.error.message); return; }
    S.lic = Array.isArray(r) ? r : [];
    paint();
  }

  function viewLicense() {
    if (!S.lic.length) return [h("div", { role: "status", class: "muted" }, "Đang đọc danh sách giấy phép…")];
    const th = (t) => h("th", { scope: "col", style: "text-align:left;padding:6px 8px" }, t);
    const rows = S.lic.map((m) => {
      const [cls, txt] = COMM[m.commercial] || ["", "?"];
      const first = m.optional
        ? h("label", { class: "row", style: "gap:8px" }, h("input", { type: "checkbox", checked: S.extras.has(m.id),
          onchange: (e) => { if (e.target.checked) S.extras.add(m.id); else S.extras.delete(m.id); } }), m.name, h("span", { class: "faint" }, "Tải thêm"))
        : m.name;
      return h("tr", {}, h("td", { style: "padding:6px 8px" }, first), h("td", { style: "padding:6px 8px" }, m.gb ? fmtGB(m.gb) : "—"),
        h("td", { style: "padding:6px 8px" }, m.host || "—"), h("td", { style: "padding:6px 8px" }, m.license || "—"),
        h("td", { style: "padding:6px 8px" }, chip(cls, txt)));
    });
    const table = h("table", { style: "width:100%;border-collapse:collapse" }, h("caption", { class: "faint", style: "text-align:left" }, "Giấy phép các model sẽ tải"),
      h("thead", {}, h("tr", {}, th("Model"), th("Dung lượng"), th("Nguồn tải"), th("Giấy phép"), th("Thương mại"))), h("tbody", {}, ...rows));
    const agree = h("label", { class: "row", style: "gap:8px" }, h("input", { type: "checkbox", checked: S.agreed,
      onchange: (e) => { S.agreed = e.target.checked; paintFooter(); } }), "Tôi đã đọc và đồng ý các giấy phép trên");
    return [h("div", { class: "card col", style: "overflow:auto" }, table), agree, S.startErr ? alertBox(S.startErr) : null].filter(Boolean);
  }

  async function startInstall(resume) {
    S.startErr = null;
    const r = resume
      ? await call(ctx, "setup_start", resume.choice, resume.extras || [], true)
      : await call(ctx, "setup_start", S.choice, [...S.extras], S.agreed);
    if (!alive()) return;
    if (r.error) { S.startErr = r.error.message; if (resume) { S.step = 4; } paint(); return; }
    go(4);
  }

  // ---- Bước 4 ----
  const progGuard = makeGuard();
  async function pollProgress() {
    const once = () => progGuard.run(async () => {
      const r = await call(ctx, "setup_progress");
      if (!alive()) { stop(); return; }
      if (r.error) return;
      S.prog = r;
      paintBody4();
    });
    stop();                       // go(4) có thể gọi chồng: luôn dọn timer cũ trước khi đặt timer mới
    S.timer = setInterval(once, 1000);
    await once();
  }
  function paintBody4() { if (S.step === 4) { body.replaceChildren(...viewInstall()); paintFooter(); } }

  function itemRow(it) {
    const lbl = rowLabel(it), run = it.status === "run";
    const mark = it.status === "done" || it.status === "reuse" ? "✓" : it.status === "error" ? "✗" : run ? "↻" : "…";
    const right = [];
    if (run && it.gb > 0) {
      const pct = Math.min(100, Math.round((it.done_gb / it.gb) * 100));
      right.push(h("span", { class: "muted" }, lbl), h("progress", { max: 100, value: pct, role: "progressbar", "aria-label": `${it.label}: ${pct}%`, "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }),
        h("span", { class: "faint" }, `${fmtGB(it.done_gb)}${fmtSpeed(it.speed) ? ` · ${fmtSpeed(it.speed)}` : ""}`));
    } else if (it.status === "error") {
      right.push(h("span", { class: "err", style: "margin:0" }, `${it.error || "Lỗi"}${it.done_gb > 0 ? ` — giữ ${fmtGB(it.done_gb)} đã tải` : ""}`),
        h("button", { type: "button", class: "btn-sm", onclick: async () => { await call(ctx, "setup_retry", it.id); } }, "Thử lại"));
    } else right.push(h("span", { class: it.status === "wait" ? "faint" : "muted" }, lbl));
    return h("div", { class: "row wrap", style: "gap:10px" }, h("span", { "aria-hidden": "true" }, mark),
      h("span", { class: "grow" }, `${it.label}${it.gb >= 0.5 && !run ? ` ${fmtGB(it.gb)}` : ""}`), ...right);
  }

  function viewInstall() {
    const p = S.prog;
    if (!p || !p.items || !p.items.length) {
      const rs = S.resume;
      return [h("div", { role: "status", class: "muted" }, rs ? "Lần cài trước chưa xong." : "Chưa có việc cài nào."),
        rs ? h("button", { type: "button", class: "btn", onclick: () => startInstall(rs) }, "Tiếp tục cài") : null, S.startErr ? alertBox(S.startErr) : null].filter(Boolean);
    }
    const head = h("div", { class: "row wrap", role: "status", style: "gap:12px" },
      h("span", { class: "grow" }, `Tổng: ${fmtGB(p.done_gb)} / ${fmtGB(p.total_gb)}${fmtEta(p.eta_s) ? ` · ${fmtEta(p.eta_s)}` : ""}`),
      p.finished ? null : h("button", { type: "button", class: "btn-ghost", onclick: async () => { await call(ctx, p.paused ? "setup_resume" : "setup_pause"); } }, p.paused ? "Tiếp tục" : "Tạm dừng"));
    const total = p.total_gb > 0 ? Math.min(100, Math.round((p.done_gb / p.total_gb) * 100)) : 100;
    const bar = h("progress", { max: 100, value: total, role: "progressbar", "aria-label": "Tiến độ chung", "aria-valuenow": total, "aria-valuemin": 0, "aria-valuemax": 100, style: "width:100%" });
    const out = [head, bar, h("div", { class: "card col" }, ...p.items.map(itemRow))];
    const failed = p.items.some((i) => i.status === "error");
    if (p.finished && !failed) {
      out.push(h("div", { role: "status", class: "muted" }, "Cài xong. Đóng và mở lại UGC Studio để app dùng chỗ cài mới."));
      const can = canTestRender({ launchNeeded: S.launchNeeded, sample: S.sample });
      out.push(h("div", { class: "row wrap", style: "gap:12px" }, h("a", { class: "btn", href: "#home" }, "Vào app"),
        can ? h("button", { type: "button", class: "btn-ghost", onclick: runTest }, "Render thử 3 giây") : null,
        h("a", { href: "#home", class: "faint" }, "Bỏ qua, vào app")));
      if (!can) out.push(h("p", { class: "faint", style: "margin:0" }, "Mở lại app rồi bấm Render thử ở Kiểm tra máy."));
    } else if (p.finished && failed) {
      out.push(h("div", { class: "row wrap", style: "gap:12px" }, h("a", { href: "#home", class: "faint" }, "Bỏ qua, vào app")));
    }
    if (S.testMsg) out.push(h("div", { role: "status", class: "muted" }, S.testMsg));
    out.push(h("div", {}, h("button", { type: "button", class: "btn-ghost btn-sm", onclick: () => {
      const d = ctx.dialog(`<div role="dialog" aria-labelledby="lg-h" class="card col" style="max-width:460px;width:calc(100% - 48px)"><h2 id="lg-h">Nhật ký cài</h2><p>Nhật ký nằm trong <code class="mono" id="lg-p"></code> (file install-*.log).</p><div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="lg-x">Đóng</button></div></div>`);
      d.querySelector("#lg-p").textContent = p.log_dir || "thư mục logs";
      d.querySelector("#lg-x").addEventListener("click", ctx.closeDialog);
    } }, "Xem nhật ký")));
    return out;
  }

  async function runTest() {
    S.testMsg = "Đang render thử 1 cảnh…"; paintBody4();
    const r = await call(ctx, "setup_test_render");
    if (r.error) { S.testMsg = r.error.message; paintBody4(); return; }
    const st = await ctx.poll(r.job, { host: body, label: "Đang render thử…" });
    if (!alive()) return;
    S.testMsg = st.state === "done" ? "Render thử xong." : (st.error && st.error.message) || "Render thử không xong.";
    paintBody4();
  }

  // ---- Vào màn ----
  const st = await call(ctx, "setup_status");
  const p0 = await call(ctx, "setup_progress");
  if (!alive()) return;
  if (st.resume) S.resume = st.resume;
  S.launchNeeded = st.needed !== false;       // chỉ khi máy đã đủ từ lúc mở app thì Render thử mới chạy được
  S.sample = !!st.sample;
  if (p0 && p0.items && p0.items.length) { S.prog = p0; go(4); return; }
  if (st.unfinished && st.resume) { S.step = 4; paint(); return; }
  paint();
  probe();
}
