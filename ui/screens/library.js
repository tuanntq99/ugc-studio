import { esc } from "../esc.js";
import { ico } from "../icons.js";
import { ask } from "../lib/dialog.js";
import { MAX_PROMPT_CHARS, PACE_LABELS, beatSummary, estimatePromptLength, formatBeatsText, validatePatternForm } from "../lib/patternfmt.js";
import {
  ACTION_CAT_LABELS, ACTION_STATUS_LABELS, FRAMEWORK_LABELS, HOOK_STATUS_LABELS, HOOK_TYPE_LABELS,
  PATTERN_STATUS_LABELS, PLATFORM_LABELS, filterActions, filterHooks, filterPatterns, validateActionForm, validateHookForm, validateVideoUrlInput,
} from "../lib/libraryfmt.js";

const DEFAULT_BEATS_TEXT = [
  "talk|2.2-3.0|hoi|hook|Nêu vấn đề từ facts và cầm sản phẩm ngang ngực",
  "talk|2.5-3.2|haohung|demo|Khoe thông số nổi bật trong khung hình liền mạch",
  "talk|2.4-3.1|nhonhe|facts|Đọc đúng 1-2 thông tin từ nhãn hộp",
  "talk|2.0-2.7|chot|cta|Mời bấm giỏ hàng góc trái xem chi tiết",
].join("\n");

const TABS = [
  { id: "templates", label: "Công thức kịch bản" },
  { id: "hooks", label: "Kho Hook (3 giây đầu)" },
  { id: "actions", label: "Kho Action & Clip tái dùng" },
];

function chipBarHtml(opts, active, dataAttr) {
  return opts.map(([v, l]) =>
    `<button type="button" class="sz-btn" ${dataAttr}="${esc(v)}" aria-pressed="${active === v ? "true" : "false"}">${esc(l)}</button>`
  ).join("");
}

export async function render(ctx, el) {
  const api = ctx.api;
  let activeTab = (ctx.state && ctx.state.libraryTab) || "templates";
  let patterns = [];
  let hooks = [];
  let actions = [];
  let videos = [];
  let chars = [];

  // Bộ lọc & chọn
  let patPlat = "";
  let patStatus = "";
  let patQuery = "";
  let selPatId = "";

  let hookPlat = "";
  let hookType = "";
  let hookStatus = "";
  let hookQuery = "";

  let actCat = "";
  let actSrc = ""; // "" | "clip" | "prompt"
  let actStatus = "";
  let actQuery = "";

  el.innerHTML = `<div class="page">
    <style>
      .lib-tabs{display:flex;gap:8px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:10px}
      .lib-tab{min-height:42px;padding:8px 14px;border-radius:10px;border:1px solid var(--line);background:var(--surf);color:var(--ink2);font:700 14px 'Nunito',sans-serif;cursor:pointer}
      .lib-tab[aria-selected="true"]{background:var(--pri);color:#fff;border-color:var(--pri)}
      .lib-master{display:grid;grid-template-columns:minmax(260px,340px) minmax(0,1fr);gap:14px;align-items:start}
      @media (max-width:860px){.lib-master{grid-template-columns:1fr}}
      .pat-item{width:100%;text-align:left;padding:12px;border-radius:12px;border:1px solid var(--line);background:var(--surf);color:inherit;cursor:pointer;display:flex;flex-direction:column;gap:6px;font:inherit}
      .pat-item:hover{background:var(--surf2)}
      .pat-item[aria-current="true"]{border:2px solid var(--pri);background:var(--surf2)}
      .act-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(235px,1fr));gap:12px}
      .act-card{border:1px solid var(--line);border-radius:14px;padding:12px;background:var(--surf);display:flex;flex-direction:column;gap:8px}
      .act-vid{width:100%;aspect-ratio:9/16;max-height:220px;border-radius:10px;background:#111;object-fit:cover;display:block}
      .hook-card{border:1px solid var(--line);border-radius:12px;padding:12px;background:var(--surf);display:flex;flex-direction:column;gap:8px}
    </style>
    <div class="row wrap" style="align-items:center;gap:10px">
      <div class="grow">
        <h1>Kho Kịch Bản &amp; Action</h1>
        <p class="faint" style="margin:2px 0 0">Công thức review TikTok Shop · Shopee Video · YouTube Shorts, Kho Hook 3s đầu và thư viện Action / Clip tái dùng 0s GPU.</p>
      </div>
    </div>
    <div class="lib-tabs" role="tablist" aria-label="Phân khu thư viện"></div>
    <div id="lib-body" class="col" style="gap:14px"></div>
  </div>`;

  const tabBar = el.querySelector(".lib-tabs");
  const body = el.querySelector("#lib-body");

  async function loadAll() {
    const [rp, rh, ra, rv, rc] = await Promise.all([
      api.list_patterns ? api.list_patterns() : Promise.resolve({ patterns: [] }),
      api.list_hooks ? api.list_hooks() : Promise.resolve({ hooks: [] }),
      api.list_actions ? api.list_actions() : Promise.resolve({ actions: [] }),
      api.list_videos ? api.list_videos() : Promise.resolve({ videos: [] }),
      api.list_chars ? api.list_chars() : Promise.resolve({ chars: [] }),
    ]);
    if (!el.isConnected) return;
    patterns = (rp && rp.patterns) || [];
    hooks = (rh && rh.hooks) || [];
    actions = (ra && ra.actions) || [];
    videos = (rv && rv.videos) || [];
    chars = (rc && rc.chars) || [];
    if (!selPatId || !patterns.some((p) => p.id === selPatId)) {
      selPatId = (patterns[0] && patterns[0].id) || "";
    }
    drawTabs();
    drawBody();
  }

  function drawTabs() {
    const counts = { templates: patterns.length, hooks: hooks.length, actions: actions.length };
    tabBar.innerHTML = TABS.map((t) =>
      `<button type="button" class="lib-tab" role="tab" data-tab="${t.id}" aria-selected="${activeTab === t.id ? "true" : "false"}">${esc(t.label)} (${counts[t.id] ?? 0})</button>`
    ).join("");
    tabBar.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.onclick = () => {
        activeTab = btn.dataset.tab;
        if (ctx.state) ctx.state.libraryTab = activeTab;
        drawTabs();
        drawBody();
      };
    });
  }

  function drawBody() {
    if (activeTab === "templates") drawTemplatesTab();
    else if (activeTab === "hooks") drawHooksTab();
    else drawActionsTab();
  }

  // ===================== TAB 1: CÔNG THỨC KỊCH BẢN =====================
  function drawTemplatesTab() {
    const shown = filterPatterns(patterns, { platform: patPlat, status: patStatus, query: patQuery });
    if (shown.length && !shown.some((p) => p.id === selPatId)) selPatId = shown[0].id;
    const sel = shown.find((p) => p.id === selPatId) || null;

    body.innerHTML = `
      <div class="card col" style="gap:10px">
        <div class="row wrap" style="gap:10px;align-items:flex-end">
          <div style="flex:1 1 220px"><label class="lbl" for="pat-q">Tìm công thức</label><input type="search" id="pat-q" value="${esc(patQuery)}" placeholder="Tên công thức, ngành hàng, hook..."></div>
          <div><label class="lbl" for="pat-st">Trạng thái</label>
            <select id="pat-st">
              <option value="">Tất cả</option>
              ${Object.entries(PATTERN_STATUS_LABELS).map(([k, v]) => `<option value="${k}"${patStatus === k ? " selected" : ""}>${esc(v)}</option>`).join("")}
            </select></div>
          <button type="button" class="btn-ghost btn-sm" id="pat-learn-btn">+ Học từ Link / MP4</button>
          <button type="button" class="btn-ghost btn-sm" id="pat-extract-btn">Rút từ video đã làm</button>
          <button type="button" class="btn-ghost btn-sm" id="pat-restore-btn">Khôi phục mẫu chuẩn</button>
          <button type="button" class="btn btn-sm" id="pat-new-btn">${ico("plus", 16)} Mẫu mới</button>
        </div>
        <div class="sz-bar" role="group" aria-label="Lọc nền tảng">
          ${chipBarHtml([["", "Mọi nền tảng"], ...Object.entries(PLATFORM_LABELS)], patPlat, "data-pplat")}
        </div>
      </div>
      <div class="lib-master">
        <div class="col" style="gap:8px" id="pat-list"></div>
        <div class="card col" style="gap:12px" id="pat-detail"></div>
      </div>`;

    body.querySelector("#pat-q").oninput = (e) => { patQuery = e.target.value; drawTemplatesTab(); };
    body.querySelector("#pat-st").onchange = (e) => { patStatus = e.target.value; drawTemplatesTab(); };
    body.querySelectorAll("[data-pplat]").forEach((b) => {
      b.onclick = () => { patPlat = b.dataset.pplat; drawTemplatesTab(); };
    });
    body.querySelector("#pat-new-btn").onclick = () => openPatternModal(null);
    body.querySelector("#pat-learn-btn").onclick = openLearnVideoModal;
    body.querySelector("#pat-extract-btn").onclick = openExtractModal;
    body.querySelector("#pat-restore-btn").onclick = async () => {
      const r = await api.restore_default_patterns();
      if (r && r.error) { ctx.toast(r.error.message); return; }
      ctx.toast(r.restored && r.restored.length ? `Đã khôi phục ${r.restored.length} công thức chuẩn.` : "Đã có đủ các công thức chuẩn.");
      await loadAll();
    };

    const listBox = body.querySelector("#pat-list");
    const detailBox = body.querySelector("#pat-detail");
    if (!shown.length) {
      listBox.innerHTML = `<div class="card"><p class="faint" style="margin:0">Không thấy công thức phù hợp bộ lọc.</p></div>`;
      detailBox.innerHTML = `<p class="faint" style="margin:0">Chọn hoặc tạo mới một công thức để xem chi tiết.</p>`;
      return;
    }

    listBox.innerHTML = shown.map((p) => {
      const plats = (p.platforms || []).map((k) => `<span class="chip">${esc(PLATFORM_LABELS[k] || k)}</span>`).join("");
      const stCls = p.status === "winner" ? "ok" : p.status === "draft" ? "warn" : "";
      return `<button type="button" class="pat-item" data-pid="${esc(p.id)}" aria-current="${p.id === sel?.id ? "true" : "false"}">
        <div class="row wrap" style="gap:6px;align-items:center">
          <strong class="grow">${esc(p.name)}</strong>
          <span class="chip ${stCls}">${esc(PATTERN_STATUS_LABELS[p.status] || p.status)}</span>
        </div>
        <div class="row wrap" style="gap:6px">
          <span class="chip">${esc(FRAMEWORK_LABELS[p.framework] || p.framework || "Mẫu")}</span>
          <span class="chip">${esc(beatSummary(p.beats))}</span>
          ${plats}
        </div>
      </button>`;
    }).join("");
    listBox.querySelectorAll("[data-pid]").forEach((b) => {
      b.onclick = () => { selPatId = b.dataset.pid; drawTemplatesTab(); };
    });

    if (sel) {
      const stCls = sel.status === "winner" ? "ok" : sel.status === "draft" ? "warn" : "";
      detailBox.innerHTML = `
        <div class="row wrap" style="gap:8px;align-items:center">
          <h2 class="grow" style="margin:0">${esc(sel.name)}</h2>
          <span class="chip ${stCls}">${esc(PATTERN_STATUS_LABELS[sel.status] || sel.status)}</span>
        </div>
        <div class="row wrap" style="gap:6px">
          <span class="chip ok">${esc(sel.shot_mode_hint === "multi_cut" ? "Nhiều góc cảnh" : "Khuyên dùng 1-shot")}</span>
          <span class="chip">Nhịp: ${esc(PACE_LABELS[sel.pace_hint] || sel.pace_hint)}</span>
          ${(sel.platforms || []).map((k) => `<span class="chip">${esc(PLATFORM_LABELS[k] || k)}</span>`).join("")}
          ${(sel.categories || []).map((c) => `<span class="chip">${esc(c)}</span>`).join("")}
        </div>
        <div class="col" style="gap:4px">
          <strong style="font-size:13px">Hook mẫu (${(sel.hooks || []).length}):</strong>
          <ul style="margin:0;padding-left:18px">${(sel.hooks || []).map((h) => `<li>${esc(h)}</li>`).join("")}</ul>
        </div>
        <div class="col" style="gap:6px">
          <strong style="font-size:13px">Chuỗi nhịp từng bước (${(sel.beats || []).length} beat):</strong>
          ${(sel.beats || []).map((b, idx) => `
            <div class="row wrap" style="gap:8px;align-items:baseline;padding:6px 10px;border-radius:10px;background:var(--surf2)">
              <span class="chip">${idx + 1}. ${esc(b.role)}</span>
              <span class="chip ${esc(b.type)}">${esc(b.type)} · ${b.dur_range[0]}–${b.dur_range[1]}s · ${esc(b.mood)}</span>
              <span class="grow">${esc(b.guide)}</span>
            </div>`).join("")}
        </div>
        ${sel.cta_note ? `<p style="margin:0"><strong>CTA:</strong> ${esc(sel.cta_note)}</p>` : ""}
        ${(sel.avoid && sel.avoid.length) ? `<p class="faint" style="margin:0"><strong>Tránh:</strong> ${esc(sel.avoid.join("; "))}</p>` : ""}
        <div class="row wrap" style="gap:8px;padding-top:6px;border-top:1px solid var(--line)">
          <button type="button" class="btn btn-sm" id="pat-use-btn">Dùng công thức này tạo video</button>
          <button type="button" class="btn-ghost btn-sm" id="pat-edit-btn">Sửa</button>
          <button type="button" class="btn-ghost btn-sm" id="pat-del-btn" style="color:var(--badfg)">Xóa</button>
        </div>`;

      detailBox.querySelector("#pat-use-btn").onclick = () => {
        ctx.state.preferredPatternId = sel.id;
        if (ctx.state.s3) ctx.state.s3.patternId = sel.id;
        ctx.toast(`Đã chọn sẵn công thức "${sel.name}".`);
        ctx.go(ctx.state.product ? "#new/3a" : "#new/1");
      };
      detailBox.querySelector("#pat-edit-btn").onclick = () => openPatternModal(sel);
      detailBox.querySelector("#pat-del-btn").onclick = async () => {
        const yes = await ask(ctx, { title: "Xóa công thức?", lines: [`Xóa "${sel.name}" khỏi kho? (File .bak vẫn được giữ).`], ok: "Xóa", cancel: "Hủy" });
        if (!yes) return;
        const r = await api.delete_pattern(sel.id);
        if (r && r.error) { ctx.toast(r.error.message); return; }
        ctx.toast("Đã xóa công thức.");
        await loadAll();
      };
    }
  }

  function openPatternModal(existing) {
    const p = existing || {
      id: "", name: "", categories: ["chung"], platforms: ["tiktok"], framework: "custom",
      status: "tested", shot_mode_hint: "one_shot", pace_hint: "sat", hooks: [""],
      beats: [], cta_note: "", style_notes: [], avoid: [], source_refs: [],
    };
    const isEdit = Boolean(existing);
    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="pm-h" class="card col" style="max-width:640px;width:calc(100% - 32px);max-height:90vh;overflow:auto">
      <div class="row wrap" style="align-items:center;gap:8px">
        <h2 id="pm-h" class="grow">${isEdit ? "Sửa công thức kịch bản" : "Thêm công thức kịch bản"}</h2>
        <span id="pm-chars" class="chip">0 / ${MAX_PROMPT_CHARS}</span>
      </div>
      <div id="pm-err" class="alert" role="alert" hidden></div>
      <div class="grid" style="grid-template-columns:1fr 1fr;gap:10px">
        <div><label class="lbl" for="pm-id">Mã (slug)</label><input id="pm-id" type="text" value="${esc(p.id)}" ${isEdit ? "readonly" : ""} placeholder="vd: pas-cap-toc"></div>
        <div><label class="lbl" for="pm-name">Tên công thức</label><input id="pm-name" type="text" value="${esc(p.name)}" placeholder="PAS Cấp tốc 1-Shot"></div>
        <div><label class="lbl" for="pm-fw">Khung (Framework)</label>
          <select id="pm-fw">${Object.entries(FRAMEWORK_LABELS).map(([k, v]) => `<option value="${k}"${p.framework === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
        <div><label class="lbl" for="pm-pace">Nhịp ghép</label>
          <select id="pm-pace">${Object.entries(PACE_LABELS).map(([k, v]) => `<option value="${k}"${p.pace_hint === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
        <div><label class="lbl" for="pm-cats">Ngành hàng (cách bằng dấu phẩy)</label><input id="pm-cats" type="text" value="${esc((p.categories || ["chung"]).join(", "))}"></div>
        <div><label class="lbl" for="pm-st">Trạng thái</label>
          <select id="pm-st">${Object.entries(PATTERN_STATUS_LABELS).map(([k, v]) => `<option value="${k}"${p.status === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
      </div>
      <div class="row wrap" style="gap:12px">
        <span class="lbl" style="margin:0">Nền tảng:</span>
        ${Object.entries(PLATFORM_LABELS).map(([k, v]) =>
          `<label class="row" style="gap:6px;align-items:center"><input type="checkbox" class="pm-plat" value="${k}" ${(p.platforms || ["tiktok"]).includes(k) ? "checked" : ""}> ${esc(v)}</label>`
        ).join("")}
      </div>
      <div><label class="lbl" for="pm-hooks">Hook mẫu (mỗi dòng 1 câu)</label><textarea id="pm-hooks" rows="2">${esc((p.hooks || []).join("\n"))}</textarea></div>
      <div><label class="lbl" for="pm-beats">Chuỗi beat (loại|min-max|mood|vai trò|hướng dẫn)</label><textarea id="pm-beats" rows="5">${esc(p.beats && p.beats.length ? formatBeatsText(p.beats) : DEFAULT_BEATS_TEXT)}</textarea></div>
      <div><label class="lbl" for="pm-cta">CTA gợi ý</label><input id="pm-cta" type="text" value="${esc(p.cta_note || "")}"></div>
      <div><label class="lbl" for="pm-avoid">Lưu ý tránh policy (mỗi dòng 1 ý)</label><textarea id="pm-avoid" rows="2">${esc((p.avoid || []).join("\n"))}</textarea></div>
      <div class="row" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn-ghost" id="pm-no">Hủy</button>
        <button type="button" class="btn" id="pm-ok">Lưu công thức</button>
      </div>
    </div>`);

    const updateChars = () => {
      const len = estimatePromptLength({
        name: ov.querySelector("#pm-name").value,
        pace_hint: ov.querySelector("#pm-pace").value,
        hooksText: ov.querySelector("#pm-hooks").value,
        beatsText: ov.querySelector("#pm-beats").value,
        avoidText: ov.querySelector("#pm-avoid").value,
      });
      const badge = ov.querySelector("#pm-chars");
      badge.textContent = `${len} / ${MAX_PROMPT_CHARS}`;
      badge.className = `chip ${len > MAX_PROMPT_CHARS ? "bad" : "ok"}`;
    };
    ov.querySelectorAll("input,textarea,select").forEach((elx) => elx.addEventListener("input", updateChars));
    updateChars();

    ov.querySelector("#pm-no").onclick = () => ctx.closeDialog();
    ov.querySelector("#pm-ok").onclick = async () => {
      const v = validatePatternForm({
        id: ov.querySelector("#pm-id").value,
        name: ov.querySelector("#pm-name").value,
        pace_hint: ov.querySelector("#pm-pace").value,
        categoriesText: ov.querySelector("#pm-cats").value,
        hooksText: ov.querySelector("#pm-hooks").value,
        beatsText: ov.querySelector("#pm-beats").value,
        avoidText: ov.querySelector("#pm-avoid").value,
      });
      const errEl = ov.querySelector("#pm-err");
      if (!v.ok) { errEl.textContent = v.error; errEl.hidden = false; return; }
      const plats = [...ov.querySelectorAll(".pm-plat:checked")].map((c) => c.value);
      const payload = {
        ...v.data,
        platforms: plats.length ? plats : ["tiktok"],
        framework: ov.querySelector("#pm-fw").value,
        status: ov.querySelector("#pm-st").value,
        shot_mode_hint: "one_shot",
        cta_note: ov.querySelector("#pm-cta").value.trim(),
      };
      const btn = ov.querySelector("#pm-ok");
      btn.disabled = true; errEl.hidden = true;
      try {
        const res = await api.save_pattern(payload.id, payload, true);
        if (res && res.error) { errEl.textContent = res.error.message; errEl.hidden = false; return; }
        selPatId = res.pattern.id;
        ctx.closeDialog();
        ctx.toast(`Đã lưu công thức ${res.pattern.id}.`);
        await loadAll();
      } finally { btn.disabled = false; }
    };
  }

  function openExtractModal() {
    if (!videos.length) { ctx.toast("Chưa có video nào để rút công thức."); return; }
    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="ex-h" class="card col" style="max-width:520px;width:calc(100% - 32px)">
      <h2 id="ex-h">Rút công thức từ video đã làm</h2>
      <p class="faint">Chuyển nhịp beat, độ dài và cấu trúc cảnh của video thành một công thức mẫu trong Kho Kịch Bản.</p>
      <div id="ex-err" class="alert" role="alert" hidden></div>
      <div><label class="lbl" for="ex-vid">Chọn video nguồn</label>
        <select id="ex-vid">${videos.map((v) => `<option value="${esc(v.id)}">${esc(v.id)}${v.product ? " · " + esc(v.product) : ""}</option>`).join("")}</select></div>
      <div><label class="lbl" for="ex-pid">Mã công thức mới (slug)</label><input id="ex-pid" type="text" placeholder="vd: cong-thuc-may-say-1shot"></div>
      <div><label class="lbl" for="ex-name">Tên công thức</label><input id="ex-name" type="text" placeholder="vd: Review máy sấy 1-Shot nhanh"></div>
      <div><label class="lbl" for="ex-fw">Khung (Framework)</label>
        <select id="ex-fw">${Object.entries(FRAMEWORK_LABELS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></div>
      <div class="row" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn-ghost" id="ex-no">Hủy</button>
        <button type="button" class="btn" id="ex-ok">Rút công thức</button>
      </div>
    </div>`);
    ov.querySelector("#ex-no").onclick = () => ctx.closeDialog();
    ov.querySelector("#ex-ok").onclick = async () => {
      const btn = ov.querySelector("#ex-ok"), err = ov.querySelector("#ex-err");
      const vid = ov.querySelector("#ex-vid").value;
      const pid = ov.querySelector("#ex-pid").value.trim();
      const name = ov.querySelector("#ex-name").value.trim() || `Công thức từ ${vid}`;
      const fw = ov.querySelector("#ex-fw").value;
      btn.disabled = true; err.hidden = true;
      try {
        const res = await api.extract_pattern_from_video(vid, pid, name, ["tiktok", "shopee"], fw);
        if (res && res.error) { err.textContent = res.error.message; err.hidden = false; return; }
        selPatId = res.pattern.id;
        ctx.closeDialog();
        ctx.toast(`Đã rút công thức "${res.pattern.name}".`);
        await loadAll();
      } finally { btn.disabled = false; }
    };
  }

  function openLearnVideoModal() {
    let srcMode = "url";
    let pickedToken = "";
    let pickedName = "";
    let analyzed = null;

    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="lv-h" class="card col" style="max-width:680px;width:calc(100% - 32px);max-height:90vh;overflow:auto">
      <div class="row wrap" style="align-items:center;gap:8px">
        <h2 id="lv-h" class="grow" style="margin:0">Học kịch bản &amp; Hook từ Link / MP4</h2>
        <button type="button" class="btn-ghost btn-sm" id="lv-close">Đóng</button>
      </div>
      <p class="faint" style="margin:0">Dán link video công khai (YouTube Shorts, TikTok...) hoặc chọn file MP4 trên máy. App tự đo cắt cảnh, phiên âm tiếng Việt và lọc sạch cụm chứng thực giả.</p>
      <div class="sz-bar" role="group" aria-label="Chọn nguồn video">
        <button type="button" class="sz-btn" data-lv-mode="url" aria-pressed="true">Dán Link (YT / TikTok)</button>
        <button type="button" class="sz-btn" data-lv-mode="file" aria-pressed="false">Chọn file MP4 từ máy</button>
      </div>
      <div id="lv-err" class="alert" role="alert" hidden></div>
      <div id="lv-url-box">
        <label class="lbl" for="lv-url">Link video công khai</label>
        <input id="lv-url" type="url" placeholder="https://www.youtube.com/watch?v=... hoặc https://www.youtube.com/shorts/...">
      </div>
      <div id="lv-file-box" hidden class="row wrap" style="gap:8px;align-items:center">
        <button type="button" class="btn-ghost btn-sm" id="lv-pick-btn">Chọn file video (.mp4, .mov)...</button>
        <span id="lv-file-name" class="faint">Chưa chọn file nào</span>
      </div>
      <div class="row wrap" style="gap:10px">
        <div class="grow"><label class="lbl" for="lv-cat">Ngành hàng</label><input id="lv-cat" type="text" value="chung" placeholder="đồ gia dụng, mỹ phẩm, thời trang..."></div>
        <div class="grow"><label class="lbl" for="lv-name">Tên công thức gợi ý (tùy chọn)</label><input id="lv-name" type="text" placeholder="Để trống sẽ tự đặt theo tiêu đề video"></div>
      </div>
      <label class="row" style="gap:8px;cursor:pointer;font-size:13px">
        <input type="checkbox" id="lv-claude">
        <span>Dùng Claude tổng hợp công thức sâu hơn (nếu đã bật Claude)</span>
      </label>
      <div id="lv-poll"></div>
      <div class="row" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn" id="lv-run">Phân tích video</button>
      </div>
      <div id="lv-result" hidden class="col" style="gap:12px;border-top:1px solid var(--line);padding-top:12px"></div>
    </div>`);

    const $ = (q) => ov.querySelector(q);
    const errEl = $("#lv-err"), pollEl = $("#lv-poll"), resBox = $("#lv-result"), runBtn = $("#lv-run");
    const showErr = (m) => { errEl.textContent = m || ""; errEl.hidden = !m; };

    ov.querySelectorAll("[data-lv-mode]").forEach((btn) => {
      btn.onclick = () => {
        srcMode = btn.dataset.lvMode;
        ov.querySelectorAll("[data-lv-mode]").forEach((x) => x.setAttribute("aria-pressed", x.dataset.lvMode === srcMode ? "true" : "false"));
        $("#lv-url-box").hidden = srcMode !== "url";
        $("#lv-file-box").hidden = srcMode !== "file";
        showErr("");
      };
    });
    $("#lv-close").onclick = () => ctx.closeDialog();

    $("#lv-pick-btn").onclick = async () => {
      if (!api.pick_video_file) return;
      const pk = await api.pick_video_file();
      if (pk && pk.error) { showErr(pk.error.message); return; }
      if (!pk || !pk.token) return;
      pickedToken = pk.token;
      pickedName = pk.name || "video.mp4";
      $("#lv-file-name").textContent = pickedName;
      showErr("");
    };

    function renderResult(data) {
      const ref = data.ref || {};
      const pat = data.pattern_draft;
      const hks = Array.isArray(data.hook_drafts) ? data.hook_drafts : [];
      resBox.hidden = false;
      resBox.innerHTML = `
        <div class="row wrap" style="gap:6px">
          <span class="chip ok">Ref: ${esc(ref.slug || "")}</span>
          <span class="chip">${esc(ref.duration_s || 0)}s · ${esc(ref.shot_count || 0)} cảnh</span>
          <span class="chip">ASL ${esc(ref.asl_s || 0)}s</span>
          ${ref.source_channel ? `<span class="chip">${esc(ref.source_channel)}</span>` : ""}
          <span class="chip">${esc(data.transcript_note || "")}</span>
        </div>
        <div class="col" style="gap:4px">
          <strong style="font-size:13px">Nội dung bóc tách (đã lọc policy):</strong>
          <div style="max-height:110px;overflow:auto;padding:8px;border-radius:8px;background:var(--surf2);font-size:13px">
            ${(ref.shots || []).map((s) => `<div><strong>${esc(s.start)}–${esc(s.end)}s:</strong> ${esc(s.text)}</div>`).join("")}
          </div>
        </div>
        ${pat ? `<div class="card flat col" style="padding:10px;gap:8px;background:var(--surf2)">
          <div class="row wrap" style="gap:8px;align-items:center">
            <strong class="grow">Công thức nháp: ${esc(pat.name)}</strong>
            <button type="button" class="btn-ghost btn-sm" id="lv-edit-pat">Mở trình sửa chi tiết</button>
            <button type="button" class="btn btn-sm" id="lv-save-pat">Lưu vào Kho công thức</button>
          </div>
          <div class="faint" style="font-size:13px">${esc((pat.hooks || [])[0] || "")}</div>
        </div>` : ""}
        ${hks.length ? `<div class="col" style="gap:6px">
          <strong style="font-size:13px">Hook 3s đầu rút được (${hks.length}):</strong>
          ${hks.map((hk, idx) => `<div class="row wrap" style="gap:8px;align-items:center;padding:8px;border-radius:8px;background:var(--surf2)">
            <span class="grow" style="font-size:13px">${esc(hk.text)}</span>
            <button type="button" class="btn-ghost btn-sm" data-lv-hk="${idx}">Lưu Hook</button>
          </div>`).join("")}
        </div>` : ""}`;

      if (pat) {
        resBox.querySelector("#lv-edit-pat").onclick = () => {
          ctx.closeDialog();
          openPatternModal(pat);
        };
        resBox.querySelector("#lv-save-pat").onclick = async (e) => {
          const b = e.currentTarget;
          b.disabled = true;
          const sr = await api.save_pattern(pat.id, pat, true);
          if (sr && sr.error) { b.disabled = false; showErr(sr.error.message); return; }
          selPatId = sr.pattern.id;
          b.textContent = "Đã lưu công thức";
          ctx.toast(`Đã lưu công thức "${sr.pattern.name}".`);
          await loadAll();
        };
      }
      resBox.querySelectorAll("[data-lv-hk]").forEach((btn) => {
        btn.onclick = async () => {
          const hk = hks[Number(btn.dataset.lvHk)];
          if (!hk) return;
          btn.disabled = true;
          const sr = await api.save_hook(hk.id, hk, true);
          if (sr && sr.error) { btn.disabled = false; showErr(sr.error.message); return; }
          btn.textContent = "Đã lưu Hook";
          ctx.toast(`Đã lưu hook "${sr.hook.id}".`);
          await loadAll();
        };
      });
    }

    runBtn.onclick = async () => {
      if (!api.analyze_video_to_library) { showErr("Phiên bản backend chưa hỗ trợ phân tích video."); return; }
      let val = "";
      if (srcMode === "url") {
        const chk = validateVideoUrlInput($("#lv-url").value);
        if (!chk.ok) { showErr(chk.error); return; }
        val = chk.url;
      } else {
        if (!pickedToken) { showErr("Hãy chọn 1 file video trên máy trước."); return; }
        val = pickedToken;
      }
      showErr("");
      resBox.hidden = true;
      runBtn.disabled = true;
      try {
        const r = await api.analyze_video_to_library(
          srcMode, val, $("#lv-cat").value.trim() || "chung", "", $("#lv-name").value.trim(), Boolean($("#lv-claude").checked),
        );
        if (r && r.error) { showErr(r.error.message); return; }
        const st = await ctx.poll(r.job, { host: pollEl, label: "Đang tải và phân tích video mẫu" });
        if (st.state === "cancelled") { showErr("Đã hủy phân tích."); return; }
        if (st.state !== "done" || !st.result) { showErr((st.error && st.error.message) || "Không phân tích được video."); return; }
        analyzed = st.result;
        renderResult(analyzed);
        ctx.toast(`Đã phân tích xong "${analyzed.ref?.slug || "video"}" vào analysis/refs/.`);
      } finally {
        runBtn.disabled = false;
      }
    };
  }

  // ===================== TAB 2: KHO HOOK (HOOK BANK) =====================
  function drawHooksTab() {
    const shown = filterHooks(hooks, { platform: hookPlat, hookType, status: hookStatus, query: hookQuery });
    body.innerHTML = `
      <div class="card col" style="gap:10px">
        <div class="row wrap" style="gap:10px;align-items:flex-end">
          <div style="flex:1 1 220px"><label class="lbl" for="hk-q">Tìm câu hook</label><input type="search" id="hk-q" value="${esc(hookQuery)}" placeholder="Từ khóa câu mở, gợi ý diễn..."></div>
          <div><label class="lbl" for="hk-type">Họ Hook</label>
            <select id="hk-type"><option value="">Tất cả</option>${Object.entries(HOOK_TYPE_LABELS).map(([k, v]) => `<option value="${k}"${hookType === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
          <div><label class="lbl" for="hk-st">Trạng thái</label>
            <select id="hk-st"><option value="">Tất cả</option>${Object.entries(HOOK_STATUS_LABELS).map(([k, v]) => `<option value="${k}"${hookStatus === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
          <button type="button" class="btn-ghost btn-sm" id="hk-restore-btn">Khôi phục hook mẫu</button>
          <button type="button" class="btn btn-sm" id="hk-new-btn">${ico("plus", 16)} Thêm Hook</button>
        </div>
        <div class="sz-bar" role="group" aria-label="Lọc nền tảng hook">
          ${chipBarHtml([["", "Mọi nền tảng"], ...Object.entries(PLATFORM_LABELS)], hookPlat, "data-hplat")}
        </div>
      </div>
      <div class="col" style="gap:10px" id="hk-list"></div>`;

    body.querySelector("#hk-q").oninput = (e) => { hookQuery = e.target.value; drawHooksTab(); };
    body.querySelector("#hk-type").onchange = (e) => { hookType = e.target.value; drawHooksTab(); };
    body.querySelector("#hk-st").onchange = (e) => { hookStatus = e.target.value; drawHooksTab(); };
    body.querySelectorAll("[data-hplat]").forEach((b) => { b.onclick = () => { hookPlat = b.dataset.hplat; drawHooksTab(); }; });
    body.querySelector("#hk-new-btn").onclick = () => openHookModal(null);
    body.querySelector("#hk-restore-btn").onclick = async () => {
      const r = await api.restore_default_hooks();
      if (r && r.error) { ctx.toast(r.error.message); return; }
      ctx.toast(r.restored && r.restored.length ? `Đã thêm ${r.restored.length} hook mẫu.` : "Đã có đủ hook mẫu.");
      await loadAll();
    };

    const listBox = body.querySelector("#hk-list");
    if (!shown.length) {
      listBox.innerHTML = `<div class="card"><p class="faint" style="margin:0">Chưa có hook nào khớp bộ lọc.</p></div>`;
      return;
    }
    listBox.innerHTML = shown.map((hk) => {
      const stCls = hk.status === "winner" ? "ok" : hk.status === "untested" ? "warn" : "";
      const nextSt = hk.status === "winner" ? "tested" : "winner";
      return `<article class="hook-card">
        <div class="row wrap" style="gap:6px;align-items:center">
          <span class="chip">${esc(HOOK_TYPE_LABELS[hk.hook_type] || hk.hook_type)}</span>
          <span class="chip ${stCls}">${esc(HOOK_STATUS_LABELS[hk.status] || hk.status)}</span>
          ${(hk.platforms || []).map((k) => `<span class="chip">${esc(PLATFORM_LABELS[k] || k)}</span>`).join("")}
          ${(hk.categories || []).slice(0, 2).map((c) => `<span class="chip">${esc(c)}</span>`).join("")}
          <span class="grow"></span>
          <button type="button" class="btn-ghost btn-sm" data-hcopy="${esc(hk.id)}">Chép câu</button>
          <button type="button" class="btn-ghost btn-sm" data-hst="${esc(hk.id)}:${nextSt}">${nextSt === "winner" ? "Đánh dấu Winner" : "Về Đã thử"}</button>
          <button type="button" class="btn-ghost btn-sm" data-hedit="${esc(hk.id)}">Sửa</button>
          <button type="button" class="btn-ghost btn-sm" data-hdel="${esc(hk.id)}" style="color:var(--badfg)">Xóa</button>
        </div>
        <div style="font-size:16px;font-weight:700">“${esc(hk.text)}”</div>
        ${hk.visual_cue ? `<div class="faint">Diễn xuất 3s đầu: ${esc(hk.visual_cue)}</div>` : ""}
      </article>`;
    }).join("");

    listBox.querySelectorAll("[data-hcopy]").forEach((b) => {
      b.onclick = async () => {
        const hk = hooks.find((x) => x.id === b.dataset.hcopy);
        if (!hk) return;
        try { await navigator.clipboard.writeText(hk.text); ctx.toast("Đã sao chép câu hook."); }
        catch (_) { ctx.toast(hk.text); }
      };
    });
    listBox.querySelectorAll("[data-hst]").forEach((b) => {
      b.onclick = async () => {
        const [hid, st] = b.dataset.hst.split(":");
        const r = await api.set_hook_status(hid, st);
        if (r && r.error) { ctx.toast(r.error.message); return; }
        await loadAll();
      };
    });
    listBox.querySelectorAll("[data-hedit]").forEach((b) => {
      b.onclick = () => openHookModal(hooks.find((x) => x.id === b.dataset.hedit) || null);
    });
    listBox.querySelectorAll("[data-hdel]").forEach((b) => {
      b.onclick = async () => {
        const r = await api.delete_hook(b.dataset.hdel);
        if (r && r.error) { ctx.toast(r.error.message); return; }
        ctx.toast("Đã xóa hook.");
        await loadAll();
      };
    });
  }

  function openHookModal(existing) {
    const hk = existing || { id: "", text: "", hook_type: "pain", platforms: ["tiktok"], categories: ["chung"], status: "tested", visual_cue: "", source_note: "" };
    const isEdit = Boolean(existing);
    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="hm-h" class="card col" style="max-width:560px;width:calc(100% - 32px)">
      <h2 id="hm-h">${isEdit ? "Sửa câu Hook" : "Thêm câu Hook mới"}</h2>
      <div id="hm-err" class="alert" role="alert" hidden></div>
      <div class="grid" style="grid-template-columns:1fr 1fr;gap:10px">
        <div><label class="lbl" for="hm-id">Mã (slug)</label><input id="hm-id" type="text" value="${esc(hk.id)}" ${isEdit ? "readonly" : ""} placeholder="vd: pain_da_xinh"></div>
        <div><label class="lbl" for="hm-type">Họ Hook</label>
          <select id="hm-type">${Object.entries(HOOK_TYPE_LABELS).map(([k, v]) => `<option value="${k}"${hk.hook_type === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
        <div><label class="lbl" for="hm-cats">Ngành hàng</label><input id="hm-cats" type="text" value="${esc((hk.categories || ["chung"]).join(", "))}"></div>
        <div><label class="lbl" for="hm-st">Trạng thái</label>
          <select id="hm-st">${Object.entries(HOOK_STATUS_LABELS).map(([k, v]) => `<option value="${k}"${hk.status === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
      </div>
      <div class="row wrap" style="gap:12px">
        <span class="lbl" style="margin:0">Nền tảng:</span>
        ${Object.entries(PLATFORM_LABELS).map(([k, v]) =>
          `<label class="row" style="gap:6px;align-items:center"><input type="checkbox" class="hm-plat" value="${k}" ${(hk.platforms || ["tiktok"]).includes(k) ? "checked" : ""}> ${esc(v)}</label>`
        ).join("")}
      </div>
      <div><label class="lbl" for="hm-text">Câu mở 3 giây đầu</label><textarea id="hm-text" rows="2">${esc(hk.text)}</textarea></div>
      <div><label class="lbl" for="hm-cue">Diễn xuất 3 giây đầu</label><input id="hm-cue" type="text" value="${esc(hk.visual_cue || "")}" placeholder="vd: Cầm sát ống kính, gõ nhẹ vào nhãn"></div>
      <div class="row" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn-ghost" id="hm-no">Hủy</button>
        <button type="button" class="btn" id="hm-ok">Lưu Hook</button>
      </div>
    </div>`);
    ov.querySelector("#hm-no").onclick = () => ctx.closeDialog();
    ov.querySelector("#hm-ok").onclick = async () => {
      const plats = [...ov.querySelectorAll(".hm-plat:checked")].map((c) => c.value);
      const v = validateHookForm({
        id: ov.querySelector("#hm-id").value,
        hook_type: ov.querySelector("#hm-type").value,
        categoriesText: ov.querySelector("#hm-cats").value,
        status: ov.querySelector("#hm-st").value,
        platforms: plats,
        text: ov.querySelector("#hm-text").value,
        visual_cue: ov.querySelector("#hm-cue").value,
      });
      const err = ov.querySelector("#hm-err");
      if (!v.ok) { err.textContent = v.error; err.hidden = false; return; }
      const btn = ov.querySelector("#hm-ok");
      btn.disabled = true; err.hidden = true;
      try {
        const r = await api.save_hook(v.data.id, v.data, true);
        if (r && r.error) { err.textContent = r.error.message; err.hidden = false; return; }
        ctx.closeDialog();
        ctx.toast("Đã lưu câu Hook.");
        await loadAll();
      } finally { btn.disabled = false; }
    };
  }

  // ===================== TAB 3: KHO ACTION & CLIP TÁI DÙNG =====================
  function drawActionsTab() {
    const shown = filterActions(actions, { category: actCat, source: actSrc, status: actStatus, query: actQuery });
    const withClips = actions.filter((a) => a.has_clip).length;

    body.innerHTML = `
      <div class="card col" style="gap:10px">
        <div class="row wrap" style="gap:10px;align-items:flex-end">
          <div style="flex:1 1 220px"><label class="lbl" for="act-q">Tìm cử chỉ / hành động</label><input type="search" id="act-q" value="${esc(actQuery)}" placeholder="Tên cử chỉ, mã, tag..."></div>
          <div><label class="lbl" for="act-src">Loại nguồn</label>
            <select id="act-src">
              <option value="">Tất cả (${actions.length})</option>
              <option value="clip"${actSrc === "clip" ? " selected" : ""}>Có clip sẵn [0s GPU] (${withClips})</option>
              <option value="prompt"${actSrc === "prompt" ? " selected" : ""}>Chỉ mẫu Prompt</option>
            </select></div>
          <div><label class="lbl" for="act-st">Trạng thái</label>
            <select id="act-st"><option value="">Tất cả</option>${Object.entries(ACTION_STATUS_LABELS).map(([k, v]) => `<option value="${k}"${actStatus === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
          <button type="button" class="btn-ghost btn-sm" id="act-import-btn">+ Nạp clip từ máy</button>
          <button type="button" class="btn-ghost btn-sm" id="act-restore-btn">Khôi phục 23 mẫu chuẩn</button>
          <button type="button" class="btn btn-sm" id="act-new-btn">${ico("plus", 16)} Thêm Action</button>
        </div>
        <div class="sz-bar" role="group" aria-label="Nhóm hành động">
          ${chipBarHtml([["", "Tất cả nhóm"], ...Object.entries(ACTION_CAT_LABELS)], actCat, "data-acat")}
        </div>
      </div>
      <div class="act-grid" id="act-grid"></div>`;

    body.querySelector("#act-q").oninput = (e) => { actQuery = e.target.value; drawActionsTab(); };
    body.querySelector("#act-src").onchange = (e) => { actSrc = e.target.value; drawActionsTab(); };
    body.querySelector("#act-st").onchange = (e) => { actStatus = e.target.value; drawActionsTab(); };
    body.querySelectorAll("[data-acat]").forEach((b) => { b.onclick = () => { actCat = b.dataset.acat; drawActionsTab(); }; });
    body.querySelector("#act-new-btn").onclick = () => openActionModal(null);
    body.querySelector("#act-import-btn").onclick = openImportClipModal;
    body.querySelector("#act-restore-btn").onclick = async () => {
      const r = await api.restore_default_actions();
      if (r && r.error) { ctx.toast(r.error.message); return; }
      ctx.toast(r.restored && r.restored.length ? `Đã khôi phục ${r.restored.length} hành động chuẩn.` : "Đã có đủ 23 mẫu hành động.");
      await loadAll();
    };

    const grid = body.querySelector("#act-grid");
    if (!shown.length) {
      grid.innerHTML = `<div class="card" style="grid-column:1/-1"><p class="faint" style="margin:0">Không có action nào khớp bộ lọc.</p></div>`;
      return;
    }

    grid.innerHTML = shown.map((a) => {
      const stCls = (a.status === "winner" || a.status === "tested") ? "ok" : (a.status === "review" ? "warn" : "");
      const clip0 = (a.clips && a.clips[0]) || null;
      const nextSt = a.status === "winner" ? "tested" : "winner";
      return `<article class="act-card" data-act-id="${esc(a.id)}">
        ${clip0 && clip0.url
          ? `<video class="act-vid" src="${esc(clip0.url)}" muted loop controls playsinline preload="metadata"></video>`
          : `<div class="slot" style="height:82px;font-size:12px;text-align:center;padding:8px">${esc(ACTION_CAT_LABELS[a.category] || a.category)} · Mẫu Prompt I2V</div>`}
        <div class="row wrap" style="gap:6px;align-items:center">
          <strong class="grow" style="font-size:14px">${esc(a.label || a.id)}</strong>
          <span class="chip ${stCls}">${esc(ACTION_STATUS_LABELS[a.status] || a.status)}</span>
        </div>
        <div class="row wrap" style="gap:5px">
          <span class="chip">${esc(a.id)}</span>
          ${a.has_clip ? `<span class="chip ok">0s GPU · ${a.clips_count} clip</span>` : `<span class="chip">Tối đa ${a.max_s}s</span>`}
          ${a.one_shot_ok ? `<span class="chip ok">1-Shot OK</span>` : ""}
          <span class="chip">${a.shared ? "Dùng chung" : "Theo sản phẩm"}</span>
        </div>
        <p class="faint" style="margin:0;font-size:12px;overflow-wrap:anywhere">${esc(a.prompt)}</p>
        ${clip0 ? `<div class="row wrap" style="gap:6px;align-items:center"><span class="faint" style="font-size:11px">${esc(clip0.char)}/${esc(clip0.location)}${clip0.product ? "/" + esc(clip0.product) : ""}</span><button type="button" class="btn-ghost btn-sm" data-cdel="${esc(clip0.rel)}" style="color:var(--badfg);padding:4px 8px">Xóa clip</button></div>` : ""}
        <div class="row wrap" style="gap:6px;margin-top:auto;padding-top:6px;border-top:1px solid var(--line)">
          <button type="button" class="btn-ghost btn-sm" data-ast="${esc(a.id)}:${nextSt}">${nextSt === "winner" ? "Winner" : "Đạt"}</button>
          <button type="button" class="btn-ghost btn-sm" data-aedit="${esc(a.id)}">Sửa</button>
          <button type="button" class="btn-ghost btn-sm" data-adel="${esc(a.id)}" style="color:var(--badfg)">Xóa</button>
        </div>
      </article>`;
    }).join("");

    grid.querySelectorAll("[data-ast]").forEach((b) => {
      b.onclick = async () => {
        const [k, st] = b.dataset.ast.split(":");
        const r = await api.set_action_status(k, st);
        if (r && r.error) { ctx.toast(r.error.message); return; }
        await loadAll();
      };
    });
    grid.querySelectorAll("[data-aedit]").forEach((b) => {
      b.onclick = () => openActionModal(actions.find((x) => x.id === b.dataset.aedit) || null);
    });
    grid.querySelectorAll("[data-adel]").forEach((b) => {
      b.onclick = async () => {
        const r = await api.delete_action(b.dataset.adel);
        if (r && r.error) { ctx.toast(r.error.message); return; }
        ctx.toast("Đã xóa action.");
        await loadAll();
      };
    });
    grid.querySelectorAll("[data-cdel]").forEach((b) => {
      b.onclick = async () => {
        const r = await api.delete_action_clip(b.dataset.cdel);
        if (r && r.error) { ctx.toast(r.error.message); return; }
        ctx.toast("Đã xóa file clip MP4.");
        await loadAll();
      };
    });
  }

  function openActionModal(existing) {
    const a = existing || { id: "", label: "", type: "action", category: "handheld", status: "new", max_s: 4, one_shot_ok: true, tags: [], prompt: "{Sub} holds the {product} naturally and demonstrates it clearly." };
    const isEdit = Boolean(existing);
    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="am-h" class="card col" style="max-width:560px;width:calc(100% - 32px)">
      <h2 id="am-h">${isEdit ? "Sửa Action" : "Thêm Action mới"}</h2>
      <div id="am-err" class="alert" role="alert" hidden></div>
      <div class="grid" style="grid-template-columns:1fr 1fr;gap:10px">
        <div><label class="lbl" for="am-id">Mã (slug)</label><input id="am-id" type="text" value="${esc(a.id)}" ${isEdit ? "readonly" : ""} placeholder="vd: spin_box"></div>
        <div><label class="lbl" for="am-label">Tên tiếng Việt</label><input id="am-label" type="text" value="${esc(a.label || "")}"></div>
        <div><label class="lbl" for="am-type">Loại</label>
          <select id="am-type"><option value="action"${a.type === "action" ? " selected" : ""}>action (Cảnh thao tác)</option><option value="library"${a.type === "library" ? " selected" : ""}>library (Clip thư viện 0s GPU)</option></select></div>
        <div><label class="lbl" for="am-cat">Nhóm</label>
          <select id="am-cat">${Object.entries(ACTION_CAT_LABELS).map(([k, v]) => `<option value="${k}"${a.category === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
        <div><label class="lbl" for="am-sec">Tối đa (1–5 giây)</label><input id="am-sec" type="number" min="1" max="5" step="0.5" value="${esc(String(a.max_s ?? 4))}"></div>
        <div><label class="lbl" for="am-st">Trạng thái</label>
          <select id="am-st">${Object.entries(ACTION_STATUS_LABELS).map(([k, v]) => `<option value="${k}"${a.status === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></div>
      </div>
      <div><label class="lbl" for="am-tags">Tag (cách bằng dấu phẩy)</label><input id="am-tags" type="text" value="${esc((a.tags || []).join(", "))}"></div>
      <label class="row" style="gap:8px;align-items:center"><input type="checkbox" id="am-os" ${a.one_shot_ok ? "checked" : ""}> Dùng được cho cử chỉ nhấn 1-shot</label>
      <div><label class="lbl" for="am-prompt">Prompt động tác tiếng Anh ({Sub}, {pos}, {product})</label><textarea id="am-prompt" rows="3">${esc(a.prompt)}</textarea></div>
      <div class="row" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn-ghost" id="am-no">Hủy</button>
        <button type="button" class="btn" id="am-ok">Lưu Action</button>
      </div>
    </div>`);
    ov.querySelector("#am-no").onclick = () => ctx.closeDialog();
    ov.querySelector("#am-ok").onclick = async () => {
      const v = validateActionForm({
        id: ov.querySelector("#am-id").value,
        label: ov.querySelector("#am-label").value,
        type: ov.querySelector("#am-type").value,
        category: ov.querySelector("#am-cat").value,
        max_s: ov.querySelector("#am-sec").value,
        status: ov.querySelector("#am-st").value,
        tagsText: ov.querySelector("#am-tags").value,
        one_shot_ok: ov.querySelector("#am-os").checked,
        prompt: ov.querySelector("#am-prompt").value,
      });
      const err = ov.querySelector("#am-err");
      if (!v.ok) { err.textContent = v.error; err.hidden = false; return; }
      const btn = ov.querySelector("#am-ok");
      btn.disabled = true; err.hidden = true;
      try {
        const payload = existing && existing.sample ? { ...v.data, sample: existing.sample } : v.data;
        const r = await api.save_action(ov.querySelector("#am-id").value.trim(), payload, true);
        if (r && r.error) { err.textContent = r.error.message; err.hidden = false; return; }
        ctx.closeDialog();
        ctx.toast("Đã lưu Action.");
        await loadAll();
      } finally { btn.disabled = false; }
    };
  }

  function openImportClipModal() {
    if (!chars.length) { ctx.toast("Chưa có nhân vật nào trong hệ thống."); return; }
    let pickedToken = "";
    const firstChar = chars[0];
    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="ic-h" class="card col" style="max-width:540px;width:calc(100% - 32px)">
      <h2 id="ic-h">Nạp file video thành Clip Tái Dùng (0s GPU)</h2>
      <div id="ic-err" class="alert" role="alert" hidden></div>
      <div class="grid" style="grid-template-columns:1fr 1fr;gap:10px">
        <div><label class="lbl" for="ic-char">Nhân vật</label>
          <select id="ic-char">${chars.map((c) => `<option value="${esc(c.id)}">${esc(c.name || c.id)}</option>`).join("")}</select></div>
        <div><label class="lbl" for="ic-loc">Bối cảnh</label>
          <select id="ic-loc">${(firstChar.locations || []).map((l) => `<option value="${esc(l)}">${esc(l)}</option>`).join("")}</select></div>
        <div><label class="lbl" for="ic-key">Mã Action (slug)</label><input id="ic-key" type="text" placeholder="vd: press_test_demo"></div>
        <div><label class="lbl" for="ic-label">Tên tiếng Việt</label><input id="ic-label" type="text" placeholder="vd: Bấm test gió cận cảnh"></div>
        <div><label class="lbl" for="ic-cat">Nhóm</label>
          <select id="ic-cat">${Object.entries(ACTION_CAT_LABELS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></div>
        <div><label class="lbl" for="ic-prod">Mã sản phẩm (nếu không dùng chung)</label><input id="ic-prod" type="text" value="${esc(ctx.state.product || "")}" placeholder="vd: may-say-ion"></div>
      </div>
      <label class="row" style="gap:8px;align-items:center"><input type="checkbox" id="ic-shared" checked> Dùng chung cho mọi sản phẩm (không gắn product)</label>
      <div class="row wrap" style="gap:8px;align-items:center">
        <button type="button" class="btn-ghost btn-sm" id="ic-pick">Chọn file video (.mp4/.mov)</button>
        <span class="faint" id="ic-file">Chưa chọn file</span>
      </div>
      <div class="row" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn-ghost" id="ic-no">Hủy</button>
        <button type="button" class="btn" id="ic-ok" disabled>Nạp vào Kho</button>
      </div>
    </div>`);
    ov.querySelector("#ic-char").onchange = () => {
      const c = chars.find((x) => x.id === ov.querySelector("#ic-char").value);
      ov.querySelector("#ic-loc").innerHTML = (c ? c.locations : []).map((l) => `<option value="${esc(l)}">${esc(l)}</option>`).join("");
    };
    ov.querySelector("#ic-pick").onclick = async () => {
      const p = await api.pick_video_file();
      if (!p || p.error || !p.token) return;
      pickedToken = p.token;
      ov.querySelector("#ic-file").textContent = p.name || "Đã chọn clip";
      ov.querySelector("#ic-ok").disabled = false;
    };
    ov.querySelector("#ic-no").onclick = () => ctx.closeDialog();
    ov.querySelector("#ic-ok").onclick = async () => {
      const btn = ov.querySelector("#ic-ok"), err = ov.querySelector("#ic-err");
      btn.disabled = true; err.hidden = true;
      try {
        const res = await api.import_action_clip(
          ov.querySelector("#ic-char").value,
          ov.querySelector("#ic-loc").value,
          ov.querySelector("#ic-key").value.trim(),
          pickedToken,
          ov.querySelector("#ic-prod").value.trim(),
          ov.querySelector("#ic-label").value.trim(),
          ov.querySelector("#ic-cat").value,
          null,
          ov.querySelector("#ic-shared").checked,
        );
        if (res && res.error) { err.textContent = res.error.message; err.hidden = false; return; }
        ctx.closeDialog();
        ctx.toast("Đã nạp clip tái dùng vào Kho Action.");
        await loadAll();
      } finally { btn.disabled = false; }
    };
  }

  await loadAll();
}
