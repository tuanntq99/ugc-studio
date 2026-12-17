/** ⑤ Render — preflight, theo dõi tiến độ, lỗi, xong, đã hủy. Poll render_status 1 s khi đang chạy. */
import { h, copyText } from "../lib/dom.js";
import { ask } from "../lib/dialog.js";
import { loadImage } from "../lib/img.js";
import { barPct, etaText, minutesText, shotStates, statusLine } from "../lib/renderfmt.js";
import * as pf from "../lib/policyfmt.js";
import { PACES, applyPace, paceNote, paceOf, viewAfterPace } from "../lib/pacefmt.js";
import { SAFE_ZONE_MODES, safeZoneOverlayHtml } from "../lib/safezone.js";
import { newS3 } from "./step3a.js";
import { fmtElapsed } from "../format.js";
import { esc } from "../esc.js";

const TYPE_LABEL = { talk: "talk", action: "action", insert: "insert", library: "dùng lại thư viện", broll: "B-roll sản phẩm" };
const TYPE_ORDER = ["talk", "action", "insert", "library", "broll"];
const CHIP_SYM = { done: "✓", reused: "↺", running: "…", todo: "·" };
const CHIP_CLS = { done: "chip ok", reused: "chip ok", running: "chip warn", todo: "chip" };
const PRE_STYLE = "margin:0;padding:12px;border-radius:12px;background:var(--code);max-height:260px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere";

export async function render(ctx, wiz) {
  const api = ctx.api;
  const vid = ctx.currentVid();
  wiz.main.append(h("h1", {}, "⑤ Render"));

  if (!vid) {
    wiz.main.append(h("div", { class: "alert", role: "alert" },
      "Chưa có video — quay lại bước ③ và lưu storyboard trước."));
    wiz.blocked = true;
    wiz.refresh();
    return;
  }

  wiz.main.append(h("p", { class: "faint", style: "margin-top:-6px" },
    `video: ${vid}${ctx.state.product ? " · " + ctx.state.product : ""}`));

  const body = h("div", { class: "col", style: "gap:16px" });
  wiz.main.append(body);

  let view = null;          // preflight | running | error | done | cancelled | fatal
  let pre = null;           // ảnh chụp render_preflight gần nhất
  let preErr = "";          // lỗi khi bấm Render
  let order = [];           // [{id, type}] theo thứ tự pipeline
  let last = null;          // render_status gần nhất
  let timer = null;
  let runEls = null;
  let pendingStartAt = 0;   // vừa bấm Render, chờ status báo running
  let starting = false;     // đang hỏi/gọi render_start (chặn bấm đúp)
  let pace = "vua";         // nhịp ghép của shots.json (thiếu = vua)
  let paceErr = "";         // lỗi đổi nhịp gần nhất
  let paceBusy = false;     // đang gọi set_pace
  let renderOpts = { resolution: "1080p", shot_mode: "one_shot", hero_keyframe: "", action_preset: "", subtitle_style: "karaoke", safe_zone: "tiktok_shop", bgm: "", bgm_vol: 0.18, sku_pip: false, fast_draft: false, interp: "auto", encoder: "auto" };
  let heroPoses = [];
  let actionPresets = [];
  let bgmList = [];
  let encoderLabel = "libx264";
  let optsBusy = false;
  let optsErr = "";
  let szPreview = "tiktok_shop";
  let playingShot = null;   // null = video chính/nháp | "s1".. = clip từng cảnh
  let draftBusy = false;
  let draftUrl = null;
  let draftErr = "";

  // ---------- khung chung ----------
  // khối Policy (chỉ có ở màn "xong")
  let pol = null;           // policy_status gần nhất
  let polErr = "";          // lỗi Claude / lỗi gọi API, hiện trong hộp role=alert
  let polBox = null;
  let polEls = null;        // phần tử cập nhật mỗi giây khi đang kiểm
  let polTimer = null;
  let polElapsed = 0;
  let polStep = "";
  let polOpen = false;      // bấm "Xem chi tiết" khi đã đạt
  let noteEl = null;

  function stopTick() { clearTimeout(timer); timer = null; clearTimeout(polTimer); polTimer = null; }

  function note(text, blocked = false) {
    wiz.note.textContent = text;
    wiz.blocked = blocked;
    wiz.refresh();
  }

  function reset(v) {
    stopTick();
    view = v;
    body.textContent = "";
    runEls = null;
  }

  function scheduleTick(ms) {
    stopTick();
    timer = setTimeout(tick, ms);
  }

  function drawChips(box, states) {
    box.textContent = "";
    for (const s of states) {
      box.append(h("span", { class: CHIP_CLS[s.state] || "chip", title: s.id },
        `${CHIP_SYM[s.state] || "·"} ${s.id}`));
    }
  }

  /** Số cảnh giữ lại: clip đã có trên đĩa (kể cả từ lần trước), không chỉ cảnh xong trong lần này. */
  function finishedCount(st) {
    const now = shotStates(st && st.progress, order)
      .filter((s) => s.state === "done" || s.state === "reused").length;
    return Math.max(now, (st && st.kept) || 0);
  }

  function tallyText(list) {
    const items = list || [];
    if (!items.length) return "Chưa đọc được danh sách cảnh.";
    const counts = {};
    for (const s of items) counts[s.type] = (counts[s.type] || 0) + 1;
    const parts = TYPE_ORDER.filter((t) => counts[t]).map((t) => `${counts[t]} ${TYPE_LABEL[t] || t}`);
    return `${items.length} cảnh: ${parts.join(" · ")}`;
  }

  function logBtn() {
    return h("button", { type: "button", class: "btn-ghost", onclick: () => api.open_log(vid) }, "Xem log");
  }

  // ---------- nhịp ghép ----------
  function paceGroup() {
    const locked = view === "running" || paceBusy;
    const fs = h("fieldset", { class: "col pace-group", style: "gap:6px;border:0;padding:0;margin:0" },
      h("legend", { class: "lbl", style: "padding:0;margin-bottom:4px" }, "Nhịp ghép"),
      h("div", { class: "row wrap", style: "gap:16px" },
        PACES.map((p) => h("label", { class: "row", style: "gap:6px;align-items:center" },
          h("input", {
            type: "radio", name: "pace", value: p.key, checked: pace === p.key, disabled: locked,
            onchange: () => onPaceChange(p.key),
          }), p.label))),
      h("p", { class: "faint", style: "margin:0" }, paceNote(pace)),
      paceErr ? h("div", { class: "alert", role: "alert" }, paceErr) : null);
    return fs;
  }

  function redrawPace() {
    const rb = body.querySelector(".run-btn");   // đang đổi nhịp thì không cho Render (start_render sẽ chụp shots.json giữa chừng)
    if (rb) rb.disabled = !(pre && pre.ok) || paceBusy;
    for (const el of [...body.querySelectorAll(".pace-group")]) el.replaceWith(paceGroup());
  }

  async function onPaceChange(next) {
    if (paceBusy || view === "running" || next === pace) { redrawPace(); return; }
    paceBusy = true;
    paceErr = "";
    redrawPace();
    const r = await applyPace(api, vid, pace, next);
    paceBusy = false;
    if (!wiz.main.isConnected) return;
    pace = r.pace;
    paceErr = r.error || "";
    if (r.error) { redrawPace(); return; }
    const sbs = ctx.state.sb;   // ③ đang giữ bản trong bộ nhớ của video này: cho khoảng tổng theo nhịp mới
    if (sbs && sbs.shots && (sbs.savedVid === vid || sbs.vid === vid)) sbs.shots = { ...sbs.shots, pace };
    // đổi nhịp không làm cảnh nào "đã đổi": màn xong về preflight, Render chạy mode "all" chỉ ráp lại
    if (viewAfterPace(view) !== view) {
      ctx.state.render = { vid, done: false };   // mp4 ở nhịp cũ: các bước sau khóa lại tới khi ráp lại
      wiz.refresh();
      await loadPreflight();
      return;
    }
    redrawPace();
  }

  // ---------- cài đặt chất lượng, karaoke, safe-zone, BGM, nháp nhanh ----------
  async function saveRenderOpts(patch) {
    if (optsBusy || view === "running") return;
    const prev = { ...renderOpts };
    renderOpts = { ...renderOpts, ...patch };
    optsBusy = true;
    optsErr = "";
    if (patch.safe_zone) szPreview = patch.safe_zone;
    redrawRenderOpts();
    let r;
    try { r = await api.set_render_opts(vid, renderOpts); }
    catch (e) { r = { error: { message: String((e && e.message) || e) } }; }
    optsBusy = false;
    if (!wiz.main.isConnected) return;
    if (!r || r.error) {
      renderOpts = prev;
      optsErr = (r && r.error && r.error.message) || "Không lưu được cài đặt hậu kỳ.";
      redrawRenderOpts();
      return;
    }
    renderOpts = r.render_opts || renderOpts;
    if (view === "done") {
      ctx.state.render = { vid, done: false };
      wiz.refresh();
      await loadPreflight();
      return;
    }
    redrawRenderOpts();
  }

  function redrawRenderOpts() {
    for (const el of [...body.querySelectorAll(".ropts-group")]) el.replaceWith(renderOptsGroup());
  }

  function renderOptsGroup() {
    const locked = view === "running" || optsBusy;
    const sel = (id, label, items, val, key) => h("div", {},
      h("label", { class: "lbl", htmlFor: id }, label),
      h("select", { id, disabled: locked, onchange: (e) => saveRenderOpts({ [key]: e.target.value }) },
        items.map((x) => h("option", { value: x.v, selected: x.v === val }, x.l))));
    const resSel = sel("ro-res", "Độ phân giải", [
      { v: "1080p", l: "1080×1920 (Full HD — nét SKU & chữ)" },
      { v: "720p", l: "720×1280 (Chuẩn nhẹ)" },
    ], renderOpts.resolution, "resolution");
    const modeSel = sel("ro-mode", "Chế độ nối cảnh", [
      { v: "one_shot", l: "Liền mạch 1-shot (không nhảy góc — khuyên dùng)" },
      { v: "multi_cut", l: "Nhiều góc cảnh (cắt ghép theo storyboard)" },
    ], renderOpts.shot_mode || "one_shot", "shot_mode");
    const heroItems = [{ v: "", l: "Tự động (ưu tiên cầm sản phẩm)" }, ...(heroPoses || []).map((k) => ({ v: k, l: k }))];
    const isOneShot = (renderOpts.shot_mode || "one_shot") === "one_shot";
    const heroSel = isOneShot
      ? sel("ro-hero", "Khung hình 1-shot", heroItems, renderOpts.hero_keyframe || "", "hero_keyframe")
      : null;
    const actPresetItems = [{ v: "", l: "Tự nhiên theo lời nói" }, ...(actionPresets || []).map((a) => ({ v: a.id, l: `${a.label || a.id} (${a.id})` }))];
    const actPresetSel = isOneShot
      ? sel("ro-action", "Cử chỉ nhấn 1-shot", actPresetItems, renderOpts.action_preset || "", "action_preset")
      : null;
    const subSel = sel("ro-sub", "Phụ đề burn-in", [
      { v: "karaoke", l: "Karaoke nổi từng từ (ASS)" },
      { v: "static", l: "Tĩnh từng câu (ASS)" },
      { v: "off", l: "Tắt phụ đề" },
    ], renderOpts.subtitle_style, "subtitle_style");
    const szSel = sel("ro-sz", "Vùng an toàn chữ", [
      { v: "tiktok_shop", l: "TikTok Shop (trên giỏ hàng ~50%)" },
      { v: "tiktok_std", l: "TikTok chuẩn (~35% đáy)" },
      { v: "reels", l: "Reels / Shorts (~28% đáy)" },
    ], renderOpts.safe_zone, "safe_zone");
    const bgmItems = [{ v: "", l: "(Không nhạc nền)" }, ...(bgmList || []).map((b) => ({ v: b.id, l: b.name }))];
    const bgmSel = sel("ro-bgm", "Nhạc nền BGM (auto-ducking)", bgmItems, renderOpts.bgm || "", "bgm");

    const volPct = Math.round((Number(renderOpts.bgm_vol) || 0) * 100);
    const volRange = h("input", {
      type: "range", id: "ro-vol", min: "0", max: "40", step: "2", value: String(volPct), disabled: locked || !renderOpts.bgm,
      onchange: (e) => saveRenderOpts({ bgm_vol: Number(e.target.value) / 100 }),
    });
    const pipChk = h("input", {
      type: "checkbox", checked: !!renderOpts.sku_pip, disabled: locked,
      onchange: (e) => saveRenderOpts({ sku_pip: e.target.checked }),
    });
    const fastChk = h("input", {
      type: "checkbox", checked: !!renderOpts.fast_draft, disabled: locked,
      onchange: (e) => saveRenderOpts({ fast_draft: e.target.checked }),
    });

    return h("fieldset", { class: "col ropts-group", style: "gap:10px;border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin:0;background:var(--surf2)" },
      h("div", { class: "row wrap", style: "justify-content:space-between;align-items:center" },
        h("legend", { class: "lbl", style: "padding:0;margin:0" }, "Chất lượng, Phụ đề & Nhạc nền"),
        h("div", { class: "row", style: "gap:6px" },
          (renderOpts.shot_mode || "one_shot") === "one_shot" ? h("span", { class: "chip ok" }, "1-Shot liền mạch") : null,
          h("span", { class: `chip ${encoderLabel === "h264_nvenc" ? "ok" : ""}` }, encoderLabel === "h264_nvenc" ? "GPU NVENC" : "CPU x264"),
          h("span", { class: "chip" }, "RIFE GPU / Fast"))),
      h("div", { class: "grid", style: "grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:10px" },
        resSel, modeSel, heroSel, actPresetSel, subSel, szSel, bgmSel),
      h("div", { class: "row wrap", style: "gap:16px;align-items:center" },
        h("label", { class: "row", style: "gap:8px;align-items:center" },
          h("span", { class: "faint" }, `Âm lượng BGM (${volPct}%):`), volRange),
        h("label", { class: "row", style: "gap:6px;align-items:center;cursor:pointer" }, pipChk, "Phủ ảnh SKU góc trên trái (tuỳ chọn)"),
        h("label", { class: "row", style: "gap:6px;align-items:center;cursor:pointer" }, fastChk, "Nháp nhanh (1 seed · 4 bước)")),
      optsErr ? h("div", { class: "alert", role: "alert" }, optsErr) : null);
  }

  async function onFastDraft() {
    if (draftBusy || view === "running") return;
    draftBusy = true;
    draftErr = "";
    if (view === "preflight") drawPreflight();
    else if (view === "done" && last) showDone(last);
    let r;
    try { r = await api.preview_draft_video(vid); }
    catch (e) { r = { error: { message: String((e && e.message) || e) } }; }
    draftBusy = false;
    if (!wiz.main.isConnected) return;
    if (!r || r.error) {
      draftErr = (r && r.error && r.error.message) || "Không tạo được bản nháp nhanh.";
    } else {
      draftUrl = r.url;
      playingShot = "__draft__";
      ctx.toast(`Đã dựng bản nháp nhanh (${r.seconds}s)`);
    }
    if (view === "preflight") drawPreflight();
    else if (view === "done" && last) showDone(last);
  }

  function playerBox(st, widthPx = 232) {
    const shotUrls = (st && st.shot_urls) || {};
    const mainUrl = (st && st.inline_video_url) || null;
    const dUrl = draftUrl || (st && st.draft_video_url) || null;
    let activeUrl = mainUrl || dUrl;
    let playingLabel = mainUrl ? "Video đầy đủ" : (dUrl ? "Bản nháp nhanh" : "");
    if (playingShot === "__draft__" && dUrl) {
      activeUrl = dUrl;
      playingLabel = "Bản nháp nhanh (720p)";
    } else if (playingShot && shotUrls[playingShot]) {
      activeUrl = shotUrls[playingShot];
      playingLabel = `Cảnh ${playingShot}`;
    }

    const frame = h("div", { class: "player-frame", style: `width:${widthPx}px;max-width:100%` });
    if (activeUrl) {
      frame.append(h("video", {
        src: activeUrl, controls: true, playsinline: true, preload: "metadata",
        style: "width:100%;height:100%;object-fit:contain;display:block",
      }));
    } else {
      const slot = h("div", { class: "slot", style: "width:100%;height:100%;border-radius:0" }, "⑤");
      loadPoster(slot);
      frame.append(slot);
    }
    const szHost = h("div", {});
    szHost.innerHTML = safeZoneOverlayHtml(szPreview);
    frame.append(szHost);

    const szBar = h("div", { class: "sz-bar", role: "group", "aria-label": "Vùng an toàn trên video" },
      SAFE_ZONE_MODES.map((m) => h("button", {
        type: "button", class: "sz-btn", "aria-pressed": szPreview === m.id ? "true" : "false",
        onclick: () => { szPreview = m.id; if (view === "done" && last) showDone(last); else if (view === "preflight") drawPreflight(); },
      }, m.label)));

    const shotBtns = [];
    const sIds = Object.keys(shotUrls);
    if (sIds.length) {
      if (mainUrl) {
        shotBtns.push(h("button", {
          type: "button", class: "sz-btn", "aria-pressed": !playingShot ? "true" : "false",
          onclick: () => { playingShot = null; if (view === "done" && last) showDone(last); else drawPreflight(); },
        }, "Full"));
      }
      if (dUrl) {
        shotBtns.push(h("button", {
          type: "button", class: "sz-btn", "aria-pressed": playingShot === "__draft__" ? "true" : "false",
          onclick: () => { playingShot = "__draft__"; if (view === "done" && last) showDone(last); else drawPreflight(); },
        }, "Nháp"));
      }
      for (const sid of sIds) {
        shotBtns.push(h("button", {
          type: "button", class: "sz-btn", "aria-pressed": playingShot === sid ? "true" : "false",
          onclick: () => { playingShot = sid; if (view === "done" && last) showDone(last); else drawPreflight(); },
        }, `✓ ${sid}`));
      }
    }

    return h("div", { class: "col", style: `gap:8px;width:${widthPx}px;max-width:100%;flex:none` },
      frame,
      playingLabel ? h("span", { class: "faint" }, `Đang phát: ${playingLabel}`) : null,
      szBar,
      shotBtns.length ? h("div", { class: "sz-bar", "aria-label": "Xem riêng từng cảnh" }, shotBtns) : null);
  }

  // ---------- nạp trạng thái ----------
  async function loadStatus() {
    let st;
    try { st = await api.render_status(vid); }
    catch (e) { st = { error: { message: String((e && e.message) || e) } }; }
    if (!wiz.main.isConnected) return;
    if (st.error) { showFatal(st.error.message); return; }
    last = st;
    if (st.pace) pace = paceOf({ pace: st.pace });
    if (st.render_opts) { renderOpts = st.render_opts; szPreview = st.render_opts.safe_zone || szPreview; }
    if (Array.isArray(st.hero_poses)) heroPoses = st.hero_poses;
    if (Array.isArray(st.action_presets)) actionPresets = st.action_presets;
    if (st.bgm_list) bgmList = st.bgm_list;
    if (st.encoder) encoderLabel = st.encoder;
    if (st.draft_video_url && !draftUrl) draftUrl = st.draft_video_url;
    // đã xong nhưng shots.json bị sửa sau đó → chưa coi là xong, về preflight để hỏi "chỉ cảnh đã đổi"
    ctx.state.render = { vid, done: isDone(st) };
    wiz.refresh();
    applyView(st);
  }

  // xong = render xong trong app, hoặc đã có mp4 từ trước (render ngoài app, vd skn-22s-01) và không dở;
  // shots.json sửa sau đó thì chưa coi là xong
  function isDone(st) {
    if (st.changed && st.changed.length) return false;
    if (st.pace_changed || st.render_opts_changed) return false;   // mp4 ráp ở nhịp/hậu kỳ cũ → về preflight, Render chạy "all" (chỉ ráp lại)
    // idle + mp4 chỉ coi là xong khi không có dấu vết lần render dở (progress trống hoặc đã ở bước done)
    const clean = !st.progress || st.progress.stage === "done";
    return st.state === "done" || (st.state === "idle" && !!st.mp4 && !st.interrupted && clean && !pendingStartAt);
  }

  function applyView(st) {
    if (st.order) order = st.order;
    if (st.state === "running") {
      pendingStartAt = 0;
      showRunning(st);
      scheduleTick(1000);
      return;
    }
    // vừa bấm Render: pipeline chưa kịp ghi running — giữ màn "đang chạy" thay vì nhảy về preflight
    if (st.state === "idle" && pendingStartAt && Date.now() - pendingStartAt < 90000) {
      showRunning(st);
      scheduleTick(700);
      return;
    }
    pendingStartAt = 0;
    if (isDone(st)) { showDone(st); return; }
    if (st.state === "error") { showError(st); return; }
    if (st.state === "cancelled") { showCancelled(st); return; }
    loadPreflight();
  }

  async function tick() {
    timer = null;
    if (view !== "running" || !wiz.main.isConnected) return;
    await loadStatus();
  }

  // ---------- (b) đang chạy ----------
  function showRunning(st) {
    if (view !== "running" || !runEls) {
      reset("running");
      const line = h("div", { role: "status", style: "font-weight:700" }, "Đang khởi động…");
      const clock = h("span", { class: "faint" });
      const fill = h("div", { style: "height:100%;width:0%;background:var(--pri);border-radius:999px;transition:width .2s" });
      const bar = h("div", {
        role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0",
        style: "height:10px;background:var(--track);border-radius:999px;overflow:hidden",
      }, fill);
      const eta = h("p", { class: "faint", style: "margin:0" });
      const chips = h("div", { class: "chips", "aria-label": "Trạng thái từng cảnh" });
      const cancel = h("button", { type: "button", class: "btn-ghost btn-sm", style: "border-color:var(--badfg);color:var(--badfg)" }, "Hủy");
      cancel.addEventListener("click", onCancel);
      body.append(h("div", { class: "card col", style: "gap:14px" },
        h("div", { class: "row", style: "justify-content:space-between;align-items:center;gap:12px" }, line, clock),
        bar, eta, chips, paceGroup(),
        h("div", { class: "row wrap", style: "gap:8px;align-items:center" }, logBtn(), h("span", { class: "grow" }), cancel)));
      runEls = { line, clock, bar, fill, eta, chips };
    }
    const p = st.progress;
    runEls.line.textContent = p ? statusLine(p) : "Đang khởi động…";
    runEls.clock.textContent = st.elapsed != null ? fmtElapsed(st.elapsed) : "";
    const pct = barPct(p);
    runEls.fill.style.width = `${pct}%`;
    runEls.bar.setAttribute("aria-valuenow", String(pct));
    const ran = st.elapsed != null ? `Đã chạy ${fmtElapsed(st.elapsed)}` : "";
    const eta = etaText(st.estimate_min, st.estimate_note);
    runEls.eta.textContent = [ran, eta].filter(Boolean).join(" · ");
    drawChips(runEls.chips, shotStates(p, order));
    note("Đang render — đừng đóng app.");
  }

  async function onCancel() {
    const n = finishedCount(last);
    const yes = await ask(ctx, {
      title: "Hủy render?",
      lines: [`${n} cảnh đã xong được giữ lại, lần sau chạy tiếp.`],
      ok: "Hủy render", cancel: "Chạy tiếp",
    });
    if (!yes || !wiz.main.isConnected) return;
    try { await api.render_cancel(vid); } catch (_) { /* status sẽ báo sau */ }
    await loadStatus();
  }

  // ---------- (c) lỗi ----------
  function showError(st) {
    reset("error");
    const p = st.progress || {};
    const title = p.step ? `Render dừng ở cảnh ${p.step}` : "Render dừng";
    const msg = st.message || p.message || "Lần chạy dừng giữa chừng.";
    const tail = (st.log_tail || "").slice(-2000);
    const logBox = h("pre", { class: "mono", style: PRE_STYLE }, tail || "Chưa có log.");
    body.append(h("div", { class: "card col", style: "gap:14px" },
      h("div", { class: "alert", role: "alert" }, msg),
      h("h2", {}, title),
      logBox,
      h("div", { class: "row wrap", style: "gap:8px;align-items:center" },
        h("button", { type: "button", class: "btn", onclick: onRetry }, "Chạy tiếp"),
        logBtn(),
        h("button", { type: "button", class: "btn-ghost", onclick: () => ctx.go("#new/4") }, "Về ④"))));
    note("Render dừng giữa chừng — chạy tiếp để làm nốt các cảnh còn lại.", true);
  }

  // ---------- (d) xong ----------
  function showDone(st) {
    reset("done");
    const playerCol = playerBox(st, 240);

    const exportBtn = h("button", { type: "button", class: "btn-ghost", onclick: onExport }, "Xuất video");
    exportBtn.hidden = true;   // chỉ hiện khi settings đã có export_dir
    loadExportBtn(exportBtn);

    const draftBtn = h("button", { type: "button", class: "btn-ghost", disabled: draftBusy, onclick: onFastDraft },
      draftBusy ? "Đang dựng nháp…" : "Xem nháp nhanh (0s GPU)");
    const saveActBtn = h("button", { type: "button", class: "btn-ghost", id: "save-action-btn", onclick: () => openPromoteActionDialog(st) },
      "Lưu cảnh vào Kho Action");

    const capText = st.caption || "";
    const capEl = h("pre", { class: "mono", style: PRE_STYLE }, capText || "Chưa có caption.txt.");
    const copy = h("button", {
      type: "button", class: "btn-ghost btn-sm", disabled: !capText,
      onclick: async () => {
        if (pf.policyOn(pol) && !policyPassed() && !(await askCopyAnyway())) return;
        const ok = await copyText(capText, capEl);
        ctx.toast(ok ? "Đã sao chép caption" : "Không chép được — chữ đã chọn sẵn, bấm Ctrl+C");
      },
    }, "Sao chép");

    pol = null; polErr = ""; polEls = null; polOpen = false;
    polBox = h("section", { class: "card col", style: "gap:16px", "aria-labelledby": "pol-h" });
    headChipEl = h("span", { class: "chip n" });
    noteEl = h("p", { style: "margin:0;color:var(--ink2)" }, pf.noteText(null));

    body.append(h("div", { class: "card col", style: "gap:16px" },
      h("div", { class: "row wrap", style: "gap:18px;align-items:flex-start" },
        playerCol,
        h("div", { class: "col grow", style: "gap:12px;min-width:260px" },
          h("div", { class: "row wrap", style: "gap:10px;align-items:center" },
            h("h2", {}, "Video đã xong"), headChipEl),
          st.mp4 ? h("p", { class: "mono muted", style: "margin:0;overflow-wrap:anywhere" }, st.mp4) : null,
          h("div", { class: "row wrap", style: "gap:8px;align-items:center" },
            h("button", { type: "button", class: "btn", onclick: () => api.open_video(vid) }, "Mở bằng trình phát ngoài"),
            h("button", { type: "button", class: "btn-ghost", onclick: () => api.open_folder(vid) }, "Mở thư mục"),
            exportBtn,
            draftBtn,
            saveActBtn,
            h("button", { type: "button", class: "btn-ghost", onclick: onRerender }, "Render lại")),
          draftErr ? h("div", { class: "alert", role: "alert" }, draftErr) : null,
          noteEl,
          paceGroup(),
          renderOptsGroup(),
          h("p", { style: "margin:0;font-weight:700" }, "Nhớ bật “Nội dung do AI tạo” khi đăng."))),
      ),
      polBox,
      h("div", { class: "card col", style: "gap:8px" },
        h("div", { class: "row", style: "justify-content:space-between;align-items:center" }, h("h3", {}, "Caption"), copy),
        capEl));
    syncNote();
    drawPolicy();
    loadPolicy();
  }

  // ---------- khối Policy ----------
  let headChipEl = null;

  function policyPassed() { return !!pol && !pol.stale && pol.status === "pass" && !pol.running; }

  function syncNote() {
    const st = !pf.policyOn(pol) ? "off" : policyPassed() ? "pass" : "x";
    const hc = pf.headChip(pol);
    if (headChipEl) { headChipEl.className = "chip " + hc.cls; headChipEl.textContent = hc.text; }
    if (noteEl) noteEl.textContent = pf.noteText(st);
    note(pf.noteText(st));
  }

  async function loadPolicy() {
    let r;
    try { r = await api.policy_status(vid); }
    catch (e) { r = { error: { message: String((e && e.message) || e) } }; }
    if (view !== "done" || !polBox || !polBox.isConnected) return;
    if (r && r.error) polErr = r.error.message || "Không đọc được trạng thái policy.";
    else pol = r;
    syncNote();
    drawPolicy();
    if (pol && pol.running && pol.job) schedulePoll(pol.job);
  }

  function schedulePoll(job) {
    clearTimeout(polTimer);
    polTimer = setTimeout(() => pollJob(job), 1000);
  }

  async function pollJob(job) {
    polTimer = null;
    if (view !== "done" || !polBox || !polBox.isConnected) return;
    let js;
    try { js = await api.job_status(job); }
    catch (_) { js = { state: "error", error: { message: "Mất kết nối với ứng dụng." } }; }
    if (view !== "done" || !polBox || !polBox.isConnected) return;
    if (js && (js.state === "running" || js.state === "queued" || js.state === "pending")) {
      polElapsed = js.elapsed_s || 0;
      polStep = js.step || "";
      updateRunning();
      schedulePoll(job);
      return;
    }
    // Xong, lỗi hay hủy: luôn đọc lại policy_status. Claude lỗi/hủy → vẫn chưa kiểm, không bao giờ pass.
    polErr = js && js.state === "error"
      ? ((js.error && js.error.message) || "Kiểm policy không thành công.") : "";
    await loadPolicy();
  }

  async function onPolicyCheck() {
    polErr = "";
    let r;
    try { r = await api.policy_check(vid); }
    catch (e) { r = { error: { message: String((e && e.message) || e) } }; }
    if (view !== "done" || !polBox || !polBox.isConnected) return;
    if (r && r.error) { polErr = r.error.message; drawPolicy(); return; }
    pol = { ...(pol || { status: "unchecked", items: [], manual: {}, required: [] }), running: true, job: r.job };
    polElapsed = 0; polStep = "";
    syncNote();
    drawPolicy();
    schedulePoll(r.job);
  }

  async function onPolicyCancel() {
    if (polEls && polEls.cancel) polEls.cancel.disabled = true;
    try { await api.job_cancel(pol && pol.job); } catch (_) { /* poll sẽ báo */ }
  }

  async function onTick(code, value, box) {
    box.disabled = true;
    let r;
    try { r = await api.policy_tick(vid, code, value); }
    catch (e) { r = { error: { message: String((e && e.message) || e) } }; }
    if (view !== "done" || !polBox || !polBox.isConnected) return;
    if (r && r.error) ctx.toast(r.error.message || "Không lưu được ô tick.");
    else pol = r;
    syncNote();
    drawPolicy();
    const again = polBox.querySelector(`[data-m="${code}"]`);
    if (again) again.focus();
  }

  function hhmm(iso) { return iso && iso.length >= 16 ? iso.slice(11, 16) : ""; }

  function updateRunning() {
    if (!polEls || !polEls.chip) return;
    const c = pf.statusChip({ ...pol, running: true }, polElapsed);
    polEls.chip.textContent = c.text;
    polEls.line.textContent = polStep || "Claude đang soi các khung hình của video.";
    polEls.fill.style.width = `${Math.min(90, Math.round((polElapsed / 120) * 100))}%`;
  }

  const SEC_STYLE = "margin:0;font:800 12px 'Be Vietnam Pro',sans-serif;letter-spacing:.08em;text-transform:uppercase;color:var(--ink3)";

  /** Nút "Sửa ở ③" / "Sửa theo gợi ý" cho một dòng mục (null nếu mục không sửa được). */
  function fixButtons(it) {
    const f = pf.fixable(it);
    if (!f.edit && !f.suggest) return null;
    const shot = it.shot || null;
    const row = h("span", { class: "row wrap", style: "gap:8px;margin-top:6px" });
    if (f.suggest) {
      row.append(h("button", { type: "button", class: "btn-sm", "data-fix": it.code, onclick: () => openFixDialog(shot) }, "Sửa theo gợi ý"));
    }
    if (f.edit) {
      row.append(h("button", {
        type: "button", class: "btn-ghost btn-sm", "data-edit": it.code,
        onclick: (e) => openInStep3(vid, shot, e.currentTarget),
      }, "Sửa ở ③"));
    }
    return h("span", { style: "display:block" }, row);
  }

  /** Mở video có sẵn ở ③ (không viết lại storyboard), chọn sẵn cảnh shotId. */
  async function openInStep3(vid, shotId, btn) {
    if (btn) btn.disabled = true;
    try {
      let info, v;
      try {
        info = await api.video_info(vid);
        if (info && !info.error) v = await api.validate(info.shots, info.product, info.platforms);
      } catch (e) { info = { error: { message: String((e && e.message) || e) } }; }
      if (!wiz.main.isConnected) return;
      if (!info || info.error || !v || v.error) {
        ctx.toast((info && info.error && info.error.message) || (v && v.error && v.error.message) || "Không mở được video này ở ③.");
        return;
      }
      const pid = info.product, char = info.char || null, location = info.location || null;
      const angle = { title: "(video có sẵn)", hook: "", outline: [] };
      const idx = shotId ? info.shots.shots.findIndex((s) => s.id === shotId) : -1;
      // làm lại phiên wizard cho video này: s1 của sản phẩm khác còn sót sẽ làm router đẩy về ① (review #2)
      ctx.resetWizard({
        product: pid, step1Done: true, video: { id: info.vid, shots: info.shots },
        s3: { ...newS3(pid), char, location }, angle,
        sb: {
          key: `${pid}|${char}|${location}`, shots: info.shots, vid: info.vid, savedVid: null,
          sel: idx >= 0 ? idx : 0, angleSig: JSON.stringify([angle.title, angle.hook, angle.outline]),
          issues: v, warning: "", fromVideo: true, char, location, platforms: info.platforms,
        },
      });
      ctx.go("#new/3b");
    } finally { if (btn && btn.isConnected) btn.disabled = false; }
  }

  /** Hộp "Sửa theo gợi ý" (F2): đổi tư thế không cầm sản phẩm hoặc đổi sang ảnh thật. */
  async function openFixDialog(shotId) {
    let opts;
    try { opts = await api.policy_fix_options(vid, shotId); }
    catch (e) { opts = { error: { message: String((e && e.message) || e) } }; }
    if (!wiz.main.isConnected) return;
    if (!opts || opts.error) { ctx.toast((opts && opts.error && opts.error.message) || "Không đọc được gợi ý sửa."); return; }
    const c = pf.fixChoice(opts);
    if (!c.canPose && !c.canInsert) { ctx.toast("Cảnh này chưa có gợi ý sửa tự động — dùng “Sửa ở ③”."); return; }
    const opt = (list, sel) => (list || []).map((n) => `<option value="${esc(n)}"${n === sel ? " selected" : ""}>${esc(n)}</option>`).join("");
    const poseBlock = c.canPose ? `
      <label class="row" style="gap:10px;align-items:center"><input type="radio" name="fix-act" value="pose" style="width:20px;height:20px"${c.mode === "pose" ? " checked" : ""}> Đổi tư thế không cầm sản phẩm</label>
      <select id="fix-pose" aria-label="Tư thế">${opt(opts.poses, c.pose)}</select>` : "";
    const insBlock = c.canInsert ? `
      <label class="row" style="gap:10px;align-items:center"><input type="radio" name="fix-act" value="insert" style="width:20px;height:20px"${c.mode === "insert" ? " checked" : ""}> Đổi sang ảnh thật</label>
      <select id="fix-ref" aria-label="Ảnh thật">${opt(opts.refs, c.ref)}</select>` : "";
    const note = opts.type !== "talk"
      ? `<p class="faint">Cảnh thư viện/hành động gắn với tư thế cầm chai nên chỉ đổi được sang ảnh thật.</p>` : "";
    const ov = ctx.dialog(`
      <div role="dialog" aria-labelledby="dlg-fix" class="card col" style="max-width:560px;width:calc(100% - 48px)">
        <h2 id="dlg-fix">Sửa cảnh ${esc(shotId)} theo gợi ý</h2>
        ${note}${poseBlock}${insBlock}
        <p class="faint">Lưu đè kịch bản; bản cũ được giữ thành .bak.json. App không tự render — sau đó hãy render lại cảnh đã đổi.</p>
        <div class="alert" role="alert" id="fix-err" hidden></div>
        <div class="row wrap" style="justify-content:flex-end;gap:8px">
          <button type="button" class="btn-ghost" data-k="no">Hủy</button>
          <button type="button" class="btn" data-k="yes">Áp dụng</button>
        </div>
      </div>`);
    let busy = false;
    const q = (s) => ov.querySelector(s);
    const yes = q('[data-k="yes"]'), no = q('[data-k="no"]'), errEl = q("#fix-err");
    const close = () => { ctx.closeDialog(); document.removeEventListener("keydown", onKey, true); };
    const onKey = (e) => { if (e.key === "Escape" && !busy) close(); };
    document.addEventListener("keydown", onKey, true);
    const setBusy = (b) => {
      busy = b; yes.disabled = b; no.disabled = b;
      ov.querySelectorAll("input,select").forEach((x) => { x.disabled = b; });
    };
    no.addEventListener("click", close);
    yes.addEventListener("click", async () => {
      if (busy) return;
      const chosen = q('input[name="fix-act"]:checked');
      const action = chosen ? chosen.value : c.mode;
      const ref = action === "insert" && q("#fix-ref") ? q("#fix-ref").value : null;
      const pose = action === "pose" && q("#fix-pose") ? q("#fix-pose").value : null;
      errEl.hidden = true;
      setBusy(true);
      let r;
      try { r = await api.policy_fix(vid, shotId, action, ref, pose); }
      catch (e) { r = { error: { message: String((e && e.message) || e) } }; }
      if (r && r.error) {
        if (ov.isConnected) { errEl.textContent = r.error.message || "Không áp dụng được."; errEl.hidden = false; setBusy(false); }
        return;
      }
      close();
      if (!wiz.main.isConnected) return;
      // shots.json đã đổi trên đĩa: bỏ storyboard/keyframe/render cũ trong bộ nhớ, nạp lại video này
      let info = null;
      try { info = await api.video_info(vid); } catch (_) { /* giữ state.video cũ */ }
      if (info && !info.error) ctx.state.video = { id: info.vid, shots: info.shots };
      ctx.state.sb = null; ctx.state.kf = null; ctx.state.render = null;
      ctx.toast("Đã sửa kịch bản — hãy render lại cảnh đã đổi.");
      if (r.next === "4") ctx.go("#new/4");
      else await loadStatus();
    });
    (c.canPose && c.mode === "pose" ? q("#fix-pose") : q('[data-k="yes"]')).focus();
  }

  function scriptGrid(list) {
    const ul = h("ul", { style: "list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:6px 18px" });
    for (const it of list) {
      const l = pf.itemLine(it);
      const fg = l.cls === "ok" ? "var(--okfg)" : l.cls === "warn" ? "var(--warnfg)" : "var(--badfg)";
      ul.append(h("li", {},
        h("span", { style: `color:${fg};font-weight:800` }, `${l.mark} ${it.code}`), ` ${it.msg || ""}`,
        it.hint && it.level !== "ok" ? h("span", { class: "faint", style: "display:block" }, `Gợi ý: ${it.hint}`) : null,
        fixButtons(it)));
    }
    return ul;
  }

  function frameRow(it) {
    const l = pf.itemLine(it);
    if (l.cls === "ok") {
      return h("p", { style: "margin:0;color:var(--okfg)" }, h("strong", {}, `${l.mark} ${it.code}`), ` ${it.msg || ""}`);
    }
    const bad = l.cls === "bad";
    const bg = bad ? "var(--badbg)" : "var(--warnbg)";
    const fg = bad ? "var(--badfg)" : "var(--warnfg)";
    const slot = it.frame
      ? h("div", { class: "slot", style: "width:72px;aspect-ratio:9/16;border-radius:8px;overflow:hidden;font-size:11px;flex:0 0 auto;background:var(--surf)" }, it.shot || "")
      : null;
    if (slot) loadFrame(slot, it.frame);
    return h("div", { class: "row wrap", style: `gap:14px;align-items:flex-start;padding:12px;border-radius:14px;background:${bg}` },
      slot,
      h("div", { class: "col", style: `flex:1 1 300px;min-width:0;gap:4px;color:${fg}` },
        h("strong", {}, `${l.mark} ${it.code} · ${it.msg || ""}`),
        it.hint ? h("span", { style: "color:var(--ink2)" }, `Gợi ý: ${it.hint}`) : null,
        fixButtons(it)));
  }

  async function loadFrame(box, rel) {
    let im;
    try { im = await loadImage(api, rel, "data"); } catch (_) { return; }
    if (!box.isConnected || !im || !im.data_url) return;
    box.textContent = "";
    box.append(h("img", { src: im.data_url, alt: `Khung hình ${box.dataset.shot || ""}`.trim(), style: "width:100%;height:100%;object-fit:cover;display:block" }));
  }

  function manualBlock() {
    const manual = (pol && pol.manual) || {};
    const fs = h("fieldset", { style: "margin:0;border:0;padding:0;display:flex;flex-direction:column;gap:6px" },
      h("legend", { style: SEC_STYLE + ";padding:0 0 8px" }, "Tự xác nhận khi đăng"));
    for (const code of (pol && pol.required) || []) {
      const cb = h("input", {
        type: "checkbox", "data-m": code, checked: !!manual[code], style: "width:20px;height:20px",
        onchange: (e) => onTick(code, e.target.checked, e.target),
      });
      fs.append(h("label", { style: "display:flex;align-items:center;gap:10px;min-height:44px" },
        cb, pf.MANUAL_TEXT[code] || code));
    }
    return fs;
  }

  /** Ô "Kiểm policy theo nền tảng": không tích = không kiểm; chỉ đổi platforms.json, không xóa kết quả kiểm cũ. */
  function platformRow() {
    const opts = (pol && pol.platform_options) || [];
    const cur = (pol && pol.platforms) || [];
    const busy = !!(pol && pol.running);
    return h("fieldset", { class: "row wrap", style: "gap:12px;align-items:center;border:0;padding:0;margin:0" },
      h("legend", { class: "lbl", style: "float:left;margin-right:4px" }, "Kiểm policy theo nền tảng:"),
      opts.map((o) => h("label", { class: "row", style: "gap:6px;align-items:center" },
        h("input", { type: "checkbox", checked: cur.includes(o.id), disabled: busy || platBusy,
          onchange: (e) => onPlatform(o.id, e.target.checked) }), o.label)),
      h("span", { class: "faint" }, "Không tích thì không kiểm. Nền tảng khác sẽ thêm sau."));
  }

  let platBusy = false;
  async function onPlatform(id, on) {
    const cur = (pol && pol.platforms) || [];
    const next = on ? [...new Set([...cur, id])] : cur.filter((x) => x !== id);
    platBusy = true; drawPolicy();
    let r;
    try { r = await api.set_platforms(vid, next); }
    catch (e) { r = { error: { message: String((e && e.message) || e) } }; }
    platBusy = false;
    if (view !== "done" || !polBox || !polBox.isConnected) return;
    polErr = r && r.error ? (r.error.message || "Không đổi được nền tảng.") : "";
    await loadPolicy();
  }

  function drawPolicy() {
    if (!polBox) return;
    polBox.textContent = "";
    polEls = null;
    if (pol && !pf.policyOn(pol)) {
      polBox.append(h("h2", { id: "pol-h", tabindex: "-1" }, "Policy"), platformRow());
      if (polErr) polBox.append(h("div", { class: "alert warn", role: "alert" }, polErr));
      polBox.append(h("p", { style: "margin:0;color:var(--ink2)" }, "Video này không kiểm policy. Tự đối chiếu quy định của nền tảng trước khi đăng."));
      return;
    }
    const running = !!(pol && pol.running);
    const eff = policyPassed() ? "pass" : (pol && !pol.stale && pol.status === "fail" ? "fail" : "unchecked");
    const chipSpec = pf.statusChip(pol, polElapsed);
    const chip = h("span", { class: "chip " + chipSpec.cls }, chipSpec.text);
    const hasChecked = !!(pol && pol.checked_at);

    let btn;
    if (running) {
      btn = h("button", { type: "button", class: "btn-ghost", onclick: onPolicyCancel }, "Hủy");
    } else if (eff === "pass") {
      btn = h("button", { type: "button", class: "btn-sm", "aria-expanded": String(polOpen),
        onclick: () => { polOpen = !polOpen; drawPolicy(); } }, polOpen ? "Ẩn chi tiết" : "Xem chi tiết");
    } else if (eff === "fail") {
      btn = h("button", { type: "button", class: "btn-ghost", onclick: onPolicyCheck }, "Kiểm lại");
    } else {
      const label = polErr ? "Thử lại" : hasChecked ? "Kiểm lại" : "Kiểm policy";
      btn = h("button", { type: "button", class: "btn", onclick: onPolicyCheck }, label);
    }
    polBox.append(h("div", { class: "row wrap", style: "gap:12px;align-items:center" },
      h("h2", { id: "pol-h", tabindex: "-1", class: "grow" }, "Policy TikTok Shop"), chip, btn));
    if (pol) polBox.append(platformRow());

    if (polErr) polBox.append(h("div", { class: "alert warn", role: "alert" }, polErr));

    if (running) {
      const line = h("p", { role: "status", style: "margin:0;color:var(--ink2)" }, polStep || "Claude đang soi các khung hình của video.");
      const fill = h("div", { style: "height:100%;width:0%;background:var(--pri);transition:width .5s" });
      polBox.append(line, h("div", { "aria-hidden": "true", style: "height:8px;border-radius:999px;background:var(--track);overflow:hidden" }, fill));
      polEls = { chip, line, fill, cancel: btn };
      updateRunning();
      return;
    }

    const items = (pol && pol.items) || [];
    const g = pf.groupItems(items);
    if (hasChecked && eff !== "unchecked") {
      polBox.append(h("p", { class: "faint", style: "margin:0" },
        `Kiểm lúc ${hhmm(pol.checked_at)} · theo file policies/tiktok-shop-noi-dung-gio-hang.md`));
    }

    if (pol && pol.stale) {
      polBox.append(h("p", { style: "margin:0;color:var(--ink2)" },
        `Video đã đổi sau lần kiểm${hasChecked ? ` lúc ${hhmm(pol.checked_at)}` : ""} nên kết quả cũ không còn dùng được. Hai ô “nhãn AI” và “Tiền kiểm” đã được bỏ tick vì đây là file mới.`));
      return;
    }

    if (eff === "unchecked") {
      if (!polErr) {
        const ok = g.script.filter((i) => i.level === "ok").length;
        const warn = g.script.filter((i) => i.level === "warn").length;
        const err = g.script.filter((i) => i.level === "error").length;
        const bits = [`${ok} mục đạt`];
        if (warn) bits.push(`${warn} cảnh báo`);
        if (err) bits.push(`${err} lỗi`);
        polBox.append(h("p", { style: "margin:0;color:var(--ink2)" },
          (g.script.length ? `Kịch bản: ${bits.join(", ")}. ` : "") +
          "Khung hình chưa soi — Claude cần khoảng 1–2 phút."));
      }
      return;
    }

    if (eff === "pass" && !polOpen) {
      polBox.append(h("p", { style: "margin:0;color:var(--ink2)" }, pf.summary(pol)));
      return;
    }

    polBox.append(h("div", { class: "col", style: "gap:8px" }, h("h3", { style: SEC_STYLE }, "Kịch bản"), scriptGrid(g.script)));
    const fr = h("div", { class: "col", style: "gap:10px" }, h("h3", { style: SEC_STYLE }, "Khung hình"));
    const order = { error: 0, warn: 1, ok: 2 };
    for (const it of [...g.frames].sort((a, b) => (order[a.level] ?? 0) - (order[b.level] ?? 0))) fr.append(frameRow(it));
    polBox.append(fr, manualBlock());
  }

  /** Hộp hỏi khi Sao chép caption lúc chưa đạt. true = vẫn sao chép. */
  function askCopyAnyway() {
    return new Promise((resolve) => {
      const ov = ctx.dialog(`
        <div role="dialog" aria-labelledby="dlg-pol" class="card col" style="max-width:520px;width:calc(100% - 48px)">
          <h2 id="dlg-pol">Video chưa đạt policy TikTok Shop</h2>
          <p>${esc(pf.remainingText(pol))} Đăng lúc này có thể bị tính vi phạm “nội dung không liên quan”. Vẫn sao chép caption?</p>
          <div class="row wrap" style="justify-content:flex-end;gap:8px">
            <button type="button" class="btn-ghost" data-k="copy">Vẫn sao chép</button>
            <button type="button" class="btn" data-k="see">Xem lỗi policy</button>
          </div>
        </div>`);
      const done = (v) => { ctx.closeDialog(); document.removeEventListener("keydown", onKey, true); resolve(v); };
      const onKey = (e) => { if (e.key === "Escape") done(false); };
      document.addEventListener("keydown", onKey, true);
      ov.querySelector('[data-k="copy"]').addEventListener("click", () => done(true));
      ov.querySelector('[data-k="see"]').addEventListener("click", () => {
        done(false);
        if (policyPassed()) polOpen = true;
        drawPolicy();
        if (polBox) {
          polBox.scrollIntoView({ behavior: "smooth", block: "start" });
          const hd = polBox.querySelector("#pol-h");
          if (hd) hd.focus({ preventScroll: true });
        }
      });
      ov.querySelector('[data-k="see"]').focus();
    });
  }

  async function loadPoster(box) {
    let d;
    try { d = await api.keyframe_poses(vid); } catch (_) { return; }
    if (!wiz.main.isConnected || !box.isConnected) return;
    const pose = ((d && d.poses) || []).find((p) => p.status === "done" && p.path);
    if (!pose) return;
    const im = await loadImage(api, pose.path, "data");
    if (!wiz.main.isConnected || !box.isConnected || !im || !im.data_url) return;
    box.textContent = "";
    box.append(h("img", { src: im.data_url, alt: "", style: "width:100%;height:100%;object-fit:cover;display:block" }));
  }

  // ---------- xuất video sang export_dir ----------
  let exporting = false;

  async function loadExportBtn(btn) {
    let s;
    try { s = await api.get_settings(); } catch (_) { return; }
    if (!btn.isConnected) return;
    btn.hidden = !(s && !s.error && s.export_dir);
  }

  async function callExport(overwrite) {
    try { return await api.export_video(vid, overwrite); }
    catch (e) { return { error: { message: String((e && e.message) || e) } }; }
  }

  async function onExport(e) {
    const btn = e.currentTarget;
    if (exporting) return;
    exporting = true;
    btn.disabled = true;
    try {
      let r = await callExport(false);
      if (!wiz.main.isConnected) return;
      if (r && r.exists) {
        const yes = await ask(ctx, {
          title: "Thư mục xuất đã có video này",
          lines: [`Đã có ${vid} trong thư mục xuất. Ghi đè bằng bản hiện tại?`],
          ok: "Ghi đè", cancel: "Hủy",
        });
        if (!yes || !wiz.main.isConnected) return;
        r = await callExport(true);
        if (!wiz.main.isConnected) return;
      }
      if (r && r.error) ctx.toast(r.error.message);
      else if (r && r.ok) ctx.toast(`Đã xuất ${r.files != null ? r.files + " file" : "video"} sang thư mục xuất`);
    } finally {
      exporting = false;
      if (btn.isConnected) btn.disabled = false;
    }
  }

  function openPromoteActionDialog(st) {
    const shotIds = (order || []).map((o) => o.id).filter(Boolean);
    const listIds = shotIds.length ? [...shotIds, "one_shot"] : ["s1", "one_shot"];
    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="pa-h" class="card col" style="max-width:500px;width:calc(100% - 32px)">
      <h2 id="pa-h">Lưu cảnh vào Kho Action (tái dùng 0s GPU)</h2>
      <p class="faint">Cắt đoạn clip từ video đã render lưu vào thư viện để lần sau gắn cho video khác mà không render GPU lại.</p>
      <div id="pa-err" class="alert" role="alert" hidden></div>
      <div class="grid" style="grid-template-columns:1fr 1fr;gap:10px">
        <div><label class="lbl" for="pa-shot">Chọn cảnh</label>
          <select id="pa-shot">${listIds.map((id) => `<option value="${esc(id)}">${esc(id)}</option>`).join("")}</select></div>
        <div><label class="lbl" for="pa-key">Mã Action (slug)</label><input id="pa-key" type="text" placeholder="vd: hold_smile_saved"></div>
      </div>
      <div><label class="lbl" for="pa-label">Tên tiếng Việt</label><input id="pa-label" type="text" placeholder="vd: Cầm máy sấy cười tự nhiên"></div>
      <label class="row" style="gap:8px;align-items:center"><input type="checkbox" id="pa-shared"> Lưu làm clip dùng chung mọi sản phẩm</label>
      <div class="row" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn-ghost" id="pa-no">Hủy</button>
        <button type="button" class="btn" id="pa-ok">Lưu vào Kho</button>
      </div>
    </div>`);
    ov.querySelector("#pa-no").onclick = () => ctx.closeDialog();
    ov.querySelector("#pa-ok").onclick = async () => {
      const btn = ov.querySelector("#pa-ok"), err = ov.querySelector("#pa-err");
      const shotId = ov.querySelector("#pa-shot").value;
      const key = ov.querySelector("#pa-key").value.trim();
      const label = ov.querySelector("#pa-label").value.trim();
      const shared = ov.querySelector("#pa-shared").checked;
      btn.disabled = true; err.hidden = true;
      try {
        const res = await api.promote_shot_to_library(vid, shotId, key, label || null, null, shared, null);
        if (res && res.error) { err.textContent = res.error.message; err.hidden = false; return; }
        ctx.closeDialog();
        ctx.toast(`Đã lưu clip "${res.action?.id || key}" vào Kho Action.`);
      } finally { btn.disabled = false; }
    };
  }

  async function onRerender() {
    const yes = await ask(ctx, {
      title: "Video cũ sẽ thành .bak.mp4",
      lines: ["Render lại toàn bộ video? Bản hiện tại được giữ thành .bak.mp4."],
      ok: "Render lại", cancel: "Hủy",
    });
    if (!yes || !wiz.main.isConnected) return;
    await startRender("full");
  }

  // ---------- đã hủy ----------
  function showCancelled(st) {
    reset("cancelled");
    const n = finishedCount(st);
    body.append(h("div", { class: "card col", style: "gap:14px" },
      h("div", { class: "jobline" }, "Đã hủy"),
      h("p", { style: "margin:0" }, `Đã hủy — ${n} cảnh giữ lại, lần sau chạy tiếp.`),
      h("div", { class: "row wrap", style: "gap:8px;align-items:center" },
        h("button", { type: "button", class: "btn", onclick: onRetry }, "Render tiếp"),
        logBtn())));
    note("Đã hủy — chạy tiếp khi bạn sẵn sàng.");
  }

  // ---------- (a) preflight ----------
  async function loadPreflight() {
    let p;
    try { p = await api.render_preflight(vid); }
    catch (e) { p = { error: { message: String((e && e.message) || e) } }; }
    if (!wiz.main.isConnected) return;
    if (p.error) { showFatal(p.error.message); return; }
    pre = p;
    if (p.pace) pace = paceOf({ pace: p.pace });
    if (p.render_opts) { renderOpts = p.render_opts; szPreview = p.render_opts.safe_zone || szPreview; }
    if (Array.isArray(p.hero_poses)) heroPoses = p.hero_poses;
    if (Array.isArray(p.action_presets)) actionPresets = p.action_presets;
    if (p.bgm_list) bgmList = p.bgm_list;
    if (p.encoder) encoderLabel = p.encoder;
    if (p.draft_video_url && !draftUrl) draftUrl = p.draft_video_url;
    drawPreflight();
  }

  function drawPreflight() {
    reset("preflight");
    const p = pre;
    const checks = h("div", { class: "col", style: "gap:8px" });
    for (const c of p.checks || []) {
      checks.append(h("div", { class: "row", style: "gap:10px;align-items:flex-start" },
        h("span", { class: "chip " + (c.ok ? "ok" : "bad") }, c.ok ? "✓ Đạt" : "✗ Cần sửa"),
        h("div", { class: "col", style: "gap:2px;min-width:0" },
          h("span", { style: "font-weight:700" }, c.label),
          c.ok ? null : h("span", { class: "faint" }, c.fix || ""))));
    }
    const est = p.estimate_min != null
      ? `khoảng ${minutesText(p.estimate_min)} (ước tính)`
      : "chưa ước tính được thời gian";
    const runBtn = h("button", { type: "button", class: "btn run-btn", disabled: !p.ok || paceBusy || optsBusy, onclick: onRenderClick }, "Render");
    const draftBtn = h("button", { type: "button", class: "btn-ghost", disabled: draftBusy, onclick: onFastDraft },
      draftBusy ? "Đang dựng nháp…" : "Xem nháp nhanh (0s GPU)");
    const saveActBtn = h("button", { type: "button", class: "btn-ghost", id: "save-action-btn", onclick: () => openPromoteActionDialog(st) },
      "Lưu cảnh vào Kho Action");
    const hasPreview = !!(p.inline_video_url || p.draft_video_url || draftUrl);

    body.append(h("div", { class: "card col", style: "gap:16px" },
      h("div", { class: "row wrap", style: "gap:18px;align-items:flex-start" },
        hasPreview ? playerBox({ inline_video_url: p.inline_video_url, draft_video_url: p.draft_video_url, shot_urls: (last && last.shot_urls) || {} }, 200) : null,
        h("div", { class: "col grow", style: "gap:8px;min-width:260px" },
          h("h2", {}, "Sẵn sàng render"),
          h("p", { class: "muted", style: "margin:0" }, [vid, ctx.state.product].filter(Boolean).join(" · ")),
          h("p", { class: "faint", style: "margin:0" }, tallyText(order)),
          h("p", { style: "margin:0;font-weight:700" }, est),
          p.estimate_note ? h("p", { class: "faint", style: "margin:0" }, p.estimate_note) : null)),
      p.ok ? null : h("div", { class: "alert warn", role: "alert" }, "Còn mục cần sửa trước khi render."),
      last && last.interrupted
        ? h("p", { class: "faint", style: "margin:0" }, "Lần render trước dừng giữa chừng — bấm Render để làm tiếp phần còn thiếu.")
        : null,
      preErr ? h("div", { class: "alert", role: "alert" }, preErr) : null,
      draftErr ? h("div", { class: "alert", role: "alert" }, draftErr) : null,
      paceGroup(),
      renderOptsGroup(),
      h("h3", {}, "Kiểm tra trước khi render"),
      checks,
      h("div", { class: "row wrap", style: "gap:8px;align-items:center" }, runBtn, draftBtn, logBtn())));
    note(p.ok ? "Sẵn sàng render." : "Còn mục cần sửa trước khi render.");
  }

  /** Ba lựa chọn khi có cảnh đã đổi — ask() chỉ 2 nút nên tự dựng dialog. */
  function askChanged(changed) {
    return new Promise((resolve) => {
      const ids = changed.map((c) => (typeof c === "string" ? c : c.id)).filter(Boolean);
      const ov = ctx.dialog(`
        <div role="dialog" aria-labelledby="dlg-chg" class="card col" style="max-width:560px;width:calc(100% - 48px)">
          <h2 id="dlg-chg">${ids.length} cảnh đã đổi — render lại đúng các cảnh đó?</h2>
          <p>Cảnh đã đổi: <span class="mono">${esc(ids.join(", "))}</span></p>
          <p class="faint">“Chỉ cảnh đã đổi” nhanh hơn; “Render cả bộ” dựng lại toàn bộ video.</p>
          <div class="row wrap" style="justify-content:flex-end;gap:8px">
            <button type="button" class="btn-ghost" data-k="no">Hủy</button>
            <button type="button" class="btn-ghost" data-k="all">Render cả bộ</button>
            <button type="button" class="btn" data-k="changed">Chỉ cảnh đã đổi</button>
          </div>
        </div>`);
      const done = (v) => { ctx.closeDialog(); document.removeEventListener("keydown", onKey, true); resolve(v); };
      const onKey = (e) => { if (e.key === "Escape") done(null); };
      document.addEventListener("keydown", onKey, true);
      ov.querySelector('[data-k="no"]').addEventListener("click", () => done(null));
      ov.querySelector('[data-k="all"]').addEventListener("click", () => done("full"));
      ov.querySelector('[data-k="changed"]').addEventListener("click", () => done("changed"));
      ov.querySelector('[data-k="changed"]').focus();
    });
  }

  async function onRenderClick() {
    if (!pre || !pre.ok || starting || paceBusy) return;
    starting = true;   // chặn bấm đúp khi đang hỏi / đang gọi render_start
    try {
      let mode = "all";
      if (pre.changed && pre.changed.length) {
        mode = await askChanged(pre.changed);
        if (!mode || !wiz.main.isConnected) return;
      }
      if (pre.mp4_exists) {
        const yes = await ask(ctx, {
          title: "Video cũ sẽ thành .bak.mp4",
          lines: ["Thư mục đã có video. Bản cũ được giữ thành .bak.mp4."],
          ok: "Render", cancel: "Hủy",
        });
        if (!yes || !wiz.main.isConnected) return;
      }
      await startRender(mode);
    } finally {
      starting = false;
    }
  }

  // ---------- chạy ----------
  async function startRender(mode) {
    preErr = "";
    let r;
    try { r = await api.render_start(vid, mode); }
    catch (e) { r = { error: { message: String((e && e.message) || e) } }; }
    if (!wiz.main.isConnected) return;
    if (r && r.error) {
      preErr = r.error.message;
      if (view === "preflight") drawPreflight();
      else { ctx.toast(r.error.message); await loadStatus(); }
      return;
    }
    pendingStartAt = Date.now();
    showRunning({
      state: "running", progress: null, elapsed: 0, order,
      estimate_min: pre ? pre.estimate_min : null,
      estimate_note: pre ? pre.estimate_note : null,
    });
    scheduleTick(600);
  }

  async function onRetry() { await startRender("all"); }

  // ---------- lỗi không đọc được trạng thái ----------
  function showFatal(msg) {
    reset("fatal");
    body.append(h("div", { class: "alert", role: "alert" },
      h("div", { class: "row wrap", style: "gap:10px;align-items:center" },
        h("span", {}, msg),
        h("button", {
          type: "button", class: "btn-ghost btn-sm", style: "border-color:var(--badfg);color:var(--badfg)",
          onclick: () => api.open_log(vid),
        }, "Xem log"))));
    note("Không đọc được trạng thái render.", true);
  }

  await loadStatus();
}
