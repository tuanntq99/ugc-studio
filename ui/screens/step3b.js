import { h, copyText } from "../lib/dom.js";
import { debounce } from "../lib/debounce.js";
import { ask } from "../lib/dialog.js";
import { isSlug } from "../lib/ids.js";
import { loadImage } from "../lib/img.js";
import { syllables, rate } from "../lib/syllables.js";
import { MOOD_NAMES, TYPE_NAMES, addShot, createHistory, genKeyframesCommand, groupIssues, pushHistory, redoHistory, removeShot, reorder, renumber, setField, shotText, textField, timelineWidths, totalDur, undoHistory } from "../lib/storyboard.js";
import { SAFE_ZONE_MODES, safeZoneOverlayHtml, subtitlePreviewStyle } from "../lib/safezone.js";
import { paceOf, totalRange } from "../lib/pacefmt.js";
import { ensureS3 } from "./step3a.js";

const TCOL = { talk: ["--talkbg", "--talkfg"], action: ["--actbg", "--actfg"], insert: ["--insbg", "--insfg"], library: ["--libbg", "--libfg"], broll: ["--brollbg", "--brollfg"] };
const tcol = (t) => { const c = TCOL[t] || TCOL.insert; return `background:var(${c[0]});color:var(${c[1]})`; };
const angleSig = (a) => JSON.stringify([a.title, a.hook, a.outline]);
const fmt = (n) => String(Math.round(n * 10) / 10).replace(".", ",");

/** Bước ③b Storyboard. */
export async function render(ctx, wiz) {
  const st = ctx.state, api = ctx.api;
  wiz.main.append(h("h1", {}, "③ Storyboard"));
  const s3 = await ensureS3(ctx);
  if (!wiz.main.isConnected) return;
  if (st.sb && st.sb.fromVideo && !st.sb.restored) {
    // lần vào đầu từ ⑤: ensureS3 có thể đã chọn nhân vật/bối cảnh theo cài đặt; giữ đúng của video.
    // Chỉ làm MỘT lần: sau đó người dùng đổi sản phẩm/nhân vật/bối cảnh thì bỏ storyboard video cũ (review #1).
    if (st.sb.char) s3.char = st.sb.char;
    if (st.sb.location) s3.location = st.sb.location;
    st.sb.key = `${st.product}|${s3.char}|${s3.location}`;
    st.sb.restored = true;
  }
  const pid = st.product, char = s3.char, loc = s3.location;
  const key = `${pid}|${char}|${loc}`;
  if (st.sb && st.sb.key !== key) st.sb = null;
  const fromVideo = !!(st.sb && st.sb.fromVideo);   // mở từ khối Policy ở ⑤: video có sẵn, không viết lại

  const o = await api.storyboard_options(pid, char, loc);
  if (!wiz.main.isConnected) return;
  if (o.error) { wiz.main.append(h("div", { class: "alert", role: "alert" }, o.error.message)); wiz.blocked = true; wiz.refresh(); return; }
  const opt = o;
  // Ô "Cảm xúc giọng" chỉ hiện khi nhân vật của video chọn "Theo cảm xúc" (gọi một lần, lỗi thì coi như không).
  const vc = await api.voice_char(char);
  if (!wiz.main.isConnected) return;
  const emotion = !!(vc && !vc.error && vc.pick === "emotion");
  const poseOf = (n) => opt.poses.find((p) => p.name === n);

  // ---------- khung ----------
  const summary = h("div", { class: "card flat col", id: "summary", "aria-label": "Tóm tắt storyboard" });
  const jobhost = h("div", { id: "jobhost" });
  const err = h("div", { class: "alert", role: "alert", id: "err3b", hidden: true });
  const stale = h("div", { class: "alert warn", id: "stale", hidden: true });
  const timeline = h("div", { id: "timeline", role: "group", "aria-label": "Thanh thời gian các cảnh", style: "display:flex;gap:3px;min-height:48px" });
  const tbody = h("tbody", {});
  const table = h("table", { class: "list", id: "scenes" },
    h("caption", { class: "faint", style: "text-align:left;padding:4px 0" }, "Kéo tay nắm ⠿ hoặc dùng nút ↑ ↓ để đổi thứ tự cảnh."),
    h("thead", {}, h("tr", {}, ["Thứ tự", "Khung", "Cảnh", "Giây", "Lời", "Keyframe"].map((t) => h("th", { scope: "col" }, t)))), tbody);
  const addBtn = h("button", { type: "button", class: "btn-ghost", id: "add" }, "+ Thêm cảnh");
  const undoBtn = h("button", { type: "button", class: "btn-ghost btn-sm", id: "undo3b", title: "Hoàn tác (Ctrl+Z)", disabled: true }, "↺ Hoàn tác");
  const redoBtn = h("button", { type: "button", class: "btn-ghost btn-sm", id: "redo3b", title: "Làm lại (Ctrl+Y)", disabled: true }, "↻ Làm lại");
  const panel = h("section", { class: "card col", id: "panel", "aria-label": "Sửa cảnh" });
  const saveBtn = h("button", { type: "button", class: "btn", id: "save" }, "Lưu storyboard");
  const vidIn = h("input", { type: "text", id: "vid", autocomplete: "off", "aria-label": "Mã video" });
  const reason = h("div", { class: "faint", id: "reason", role: "status" });
  const saved = h("div", { class: "alert warn", id: "saved", role: "status", hidden: true, style: "background:var(--okbg);color:var(--okfg)" });
  const regen = h("button", { type: "button", class: "btn-ghost", id: "regen" }, "Viết lại từ đầu");
  const work = h("div", { class: "col", id: "work" },
    stale, summary,
    h("section", { class: "card col", "aria-label": "Thanh thời gian và danh sách cảnh" },
      h("div", { class: "row wrap", style: "justify-content:space-between;align-items:center" },
        h("span", { class: "faint" }, "Chỉnh kịch bản & xem trước vùng an toàn 9:16"),
        h("div", { class: "row", style: "gap:6px" }, undoBtn, redoBtn)),
      timeline, h("div", { style: "max-height:360px;overflow-y:auto" }, table), h("div", { class: "row wrap" }, addBtn)),
    panel,
    h("section", { class: "card col", "aria-label": "Lưu" },
      h("div", { class: "row wrap" }, h("div", { class: "grow" }, h("label", { class: "lbl", htmlFor: "vid" }, "Mã video (thư mục videos/<mã>)"), vidIn)),
      h("div", { class: "row wrap" }, saveBtn, reason), saved));
  work.hidden = true;
  if (fromVideo) {
    regen.disabled = true;
    regen.title = "Video có sẵn không còn hướng kể gốc nên không viết lại từ đầu được.";
    vidIn.readOnly = true;
    vidIn.title = "Video có sẵn: mã video được khóa.";
  }
  wiz.main.append(h("div", { class: "row wrap" }, h("p", { class: "muted grow" }, `Sản phẩm ${pid} · nhân vật ${char} · bối cảnh ${loc}`), regen), jobhost, err, work);
  wiz.next.disabled = true; wiz.blocked = true;

  const showErr = (m) => { err.textContent = m || ""; err.hidden = !m; };
  let hlId = null;   // cảnh được tô sáng khi mở từ ⑤ (theo mã cảnh, không theo vị trí)
  let szMode = "tiktok_shop";
  let hist = null;
  let seq = 0, pending = false, busy = false, saving = false, sbRef = null;
  const sb = () => sbRef;
  // nền tảng cần kiểm policy; video cũ/mới mặc định TikTok, [] = không kiểm
  const plats = () => (sbRef && Array.isArray(sbRef.platforms) ? sbRef.platforms : ["tiktok"]);

  function syncHistBtns() {
    undoBtn.disabled = !hist || !hist.past.length || busy;
    redoBtn.disabled = !hist || !hist.future.length || busy;
  }
  function pushSnap() {
    if (!sbRef || !hist) return;
    hist = pushHistory(hist, sbRef.shots.shots);
    syncHistBtns();
  }
  const pushSnapDebounced = debounce(pushSnap, 450);
  function applyHistory(nextH) {
    if (!nextH || busy) return;
    hist = nextH;
    sb().shots = { ...sb().shots, shots: structuredClone(hist.present) };
    sb().sel = Math.max(0, Math.min(sb().sel, sb().shots.shots.length - 1));
    syncHistBtns();
    drawAll();
    touch();
  }
  undoBtn.addEventListener("click", () => hist && applyHistory(undoHistory(hist)));
  redoBtn.addEventListener("click", () => hist && applyHistory(redoHistory(hist)));
  const onUndoRedoKey = (e) => {
    if (!wiz.main.isConnected) { document.removeEventListener("keydown", onUndoRedoKey); return; }
    if (!e.ctrlKey || e.altKey || busy) return;
    const tag = (document.activeElement && document.activeElement.tagName) || "";
    if (tag === "TEXTAREA" || tag === "INPUT") return;
    if (e.key.toLowerCase() === "z" && !e.shiftKey) { e.preventDefault(); hist && applyHistory(undoHistory(hist)); }
    else if (e.key.toLowerCase() === "y" || (e.key.toLowerCase() === "z" && e.shiftKey)) { e.preventDefault(); hist && applyHistory(redoHistory(hist)); }
  };
  document.addEventListener("keydown", onUndoRedoKey);

  // ---------- kiểm tra ----------
  const validate = debounce(async () => {
    const my = ++seq;
    const r = await api.validate(sb().shots, pid, plats());
    if (my !== seq || !wiz.main.isConnected) return;
    pending = false;
    if (r.error) { sb().issues = { blocking: [{ shot: null, msg: r.error.message }], keyframe: [], warn: [], facts: sb().issues.facts }; }
    else sb().issues = r;
    drawSummary(); drawTable(); drawTimeline(); drawIssues(); drawSave();
  }, 300);
  const touch = () => { pending = true; validate(); drawSave(); };

  const groups = () => groupIssues([...sb().issues.blocking, ...sb().issues.keyframe, ...sb().issues.warn]);
  const missingPoses = () => {
    const g = groups().byShot;
    const names = sb().shots.shots.filter((s) => (g[s.id] || []).some((i) => i.level === "keyframe") && poseOf(s.keyframe)).map((s) => s.keyframe);
    return names;
  };

  // ---------- vẽ ----------
  function drawSummary() {
    const sh = sb().shots.shots, t = totalDur(sh), [lo, hi] = totalRange(opt.limits, paceOf(sb().shots));
    const nerr = sb().issues.blocking.length;
    const nkf = new Set(sb().issues.keyframe.map((i) => i.shot)).size;
    const okTotal = t >= lo && t <= hi;
    summary.textContent = "";
    summary.append(
      h("div", { class: "row wrap" },
        h("span", { class: `chip ${okTotal ? "ok" : "bad"}` }, `Tổng ${fmt(t)} giây / khung ${lo}–${hi} giây`),
        h("span", { class: `chip ${nerr ? "bad" : "ok"}` }, nerr ? `${nerr} lỗi` : "Không lỗi"),
        h("span", { class: `chip ${nkf ? "warn" : "ok"}` }, nkf ? `${nkf} cảnh chờ keyframe` : "Đủ keyframe"),
        h("span", { class: "faint" }, "Màu loại cảnh:"),
        Object.keys(TYPE_NAMES).map((k) => h("span", { class: "chip", style: tcol(k) }, TYPE_NAMES[k]))));
    const opts = opt.platforms || [];
    if (opts.length) summary.append(h("fieldset", { class: "row wrap", style: "gap:12px;align-items:center;border:0;padding:0;margin:0" },
      h("legend", { class: "lbl", style: "float:left;margin-right:4px" }, "Kiểm policy theo nền tảng:"),
      opts.map((o) => h("label", { class: "row", style: "gap:6px;align-items:center" },
        h("input", { type: "checkbox", checked: plats().includes(o.id), onchange: (e) => {
          const cur = plats();
          sb().platforms = e.target.checked ? [...new Set([...cur, o.id])] : cur.filter((x) => x !== o.id);
          touch();
        } }), o.label)),
      h("span", { class: "faint" }, plats().length ? "Không tích thì không kiểm policy." : "Đang không kiểm policy: lỗi policy không chặn lưu.")));
    const gen = groups().general.filter((i) => i.level === "error");
    if (gen.length) summary.append(h("div", { class: "alert", role: "alert" }, gen.map((i) => h("div", {}, i.msg))));
    const miss = [...new Set(missingPoses())];
    if (miss.length) {
      const cmd = genKeyframesCommand({ char, location: loc, product: pid, poses: miss });
      const code = h("code", { class: "mono", style: "overflow-wrap:anywhere;user-select:all" }, cmd);
      const cp = h("button", { type: "button", class: "btn-sm", onclick: async () => { ctx.toast((await copyText(cmd, code)) ? "Đã chép lệnh" : "Không chép tự động được, đã chọn sẵn chữ để Ctrl+C"); } }, "Chép lệnh");
      summary.append(h("div", { class: "col", style: "gap:6px" },
        h("div", { class: "faint" }, "Thiếu keyframe vẫn lưu được; chạy lệnh này (trong thư mục real-character) để tạo, bước ④ cần đủ:"),
        h("div", { class: "row wrap" }, code, cp)));
    }
  }

  function drawTimeline() {
    const sh = sb().shots.shots, w = timelineWidths(sh), g = groups().byShot;
    timeline.textContent = "";
    sh.forEach((s, i) => {
      const bad = (g[s.id] || []).some((x) => x.level === "error");
      timeline.append(h("button", { type: "button", "aria-label": `${s.id}, ${TYPE_NAMES[s.type] || s.type}, ${fmt(s.dur)} giây${bad ? ", có lỗi" : ""}`, "aria-pressed": sb().sel === i ? "true" : "false",
        title: `${s.id} · ${fmt(s.dur)} giây`, onclick: () => select(i),
        style: `flex:${w[i]} 1 0;min-width:28px;min-height:48px;border-radius:10px;font:700 12px Nunito,sans-serif;overflow:hidden;cursor:pointer;border:3px solid ${sb().sel === i ? "var(--pri)" : bad ? "var(--badfg)" : "transparent"};${tcol(s.type)}` },
        s.id));
    });
  }

  const kfCache = new Map();
  const getKf = (rel) => {
    if (!kfCache.has(rel)) kfCache.set(rel, loadImage(api, rel, "data"));
    return kfCache.get(rel);
  };

  let dragFrom = -1;
  function drawTable(focus) {
    const sh = sb().shots.shots, g = groups().byShot, lim = opt.limits;
    tbody.textContent = "";
    sh.forEach((s, i) => {
      const its = g[s.id] || [];
      const text = shotText(s), n = syllables(text), r = rate(n, s.dur);
      const kfBad = its.some((x) => x.level === "keyframe");
      const hasKf = ["talk", "action", "library"].includes(s.type);
      const thumb = h("div", { class: "slot tall", style: "overflow:hidden" }, "");
      const pose = poseOf(s.keyframe);
      if (pose && pose.keyframe) getKf(pose.keyframe).then((im) => { if (im && im.data_url) { thumb.textContent = ""; thumb.append(h("img", { src: im.data_url, alt: "", style: "width:100%;height:100%;object-fit:cover" })); } });
      else if (s.type === "broll") thumb.textContent = s.broll ? "Clip" : "SKU";
      const tr = h("tr", { draggable: true, "data-i": i, class: fromVideo && s.id === hlId ? "hl" : "", style: sb().sel === i ? "background:var(--surf2)" : "",
        ondragstart: (e) => { dragFrom = i; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(i)); },
        ondragover: (e) => { if (dragFrom >= 0) { e.preventDefault(); tr.style.outline = "2px dashed var(--pri)"; } },
        ondragleave: () => { tr.style.outline = ""; },
        ondragend: () => { dragFrom = -1; tr.style.outline = ""; },
        ondrop: (e) => { e.preventDefault(); tr.style.outline = ""; const f = dragFrom; dragFrom = -1; if (f >= 0) move(f, i); } },
        h("td", { style: "white-space:nowrap" },
          h("span", { "aria-hidden": "true", title: "Kéo để đổi thứ tự", style: "cursor:grab;display:inline-block;min-width:24px;font-size:20px;color:var(--ink3)" }, "⠿"),
          h("button", { type: "button", class: "btn-sm", "data-up": i, disabled: i === 0, style: "min-width:44px", "aria-label": `Đưa cảnh ${s.id} lên trên`, onclick: () => move(i, i - 1, `[data-up="${i - 1}"]`) }, "↑"),
          h("button", { type: "button", class: "btn-sm", "data-down": i, disabled: i === sh.length - 1, style: "min-width:44px", "aria-label": `Đưa cảnh ${s.id} xuống dưới`, onclick: () => move(i, i + 1, `[data-down="${i + 1}"]`) }, "↓")),
        h("td", {}, thumb),
        h("td", {}, h("button", { type: "button", class: "btn-sm", "aria-pressed": sb().sel === i ? "true" : "false", "aria-label": `Sửa cảnh ${s.id}`, onclick: () => select(i), "data-sel": i, style: "min-width:44px;font-weight:800" }, s.id),
          " ", h("span", { class: "chip", style: tcol(s.type) }, TYPE_NAMES[s.type] || s.type)),
        h("td", {}, fmt(s.dur)),
        h("td", { style: "overflow-wrap:anywhere;min-width:200px" },
          h("div", {}, text || h("span", { class: "faint" }, "(chưa có lời)")),
          h("div", { class: "faint" }, [s.action ? `hành động: ${s.action}` : "", s.ref ? `ảnh: ${s.ref}` : "", s.type === "broll" ? (s.broll ? `B-roll: ${s.broll}` : `SKU 1080p: ${s.sku || "chính"}`) : "", text ? `${n} âm tiết · ${fmt(r)}/s` : ""].filter(Boolean).join(" · ")),
          its.filter((x) => x.level === "error").map((x) => h("div", { class: "alert", role: "alert", style: "margin-top:4px" }, x.msg))),
        h("td", {}, hasKf ? h("span", { class: `chip ${kfBad ? "warn" : "ok"}` }, kfBad ? "chờ keyframe" : "keyframe") : h("span", { class: "faint" }, s.type === "broll" ? "0s GPU" : "—")));
      tbody.append(tr);
    });
    if (focus) { const b = tbody.querySelector(focus); if (b && !b.disabled) b.focus(); else { const a = tbody.querySelector(focus.replace("down", "up")); if (a) a.focus(); } }
  }

  function move(from, to, focusSel) {
    if (to < 0 || to >= sb().shots.shots.length || from === to) return;
    const moved = reorder(sb().shots.shots, from, to);
    const cur = sb().shots.shots[sb().sel];
    sb().sel = Math.max(0, moved.indexOf(cur));
    sb().shots = { ...sb().shots, shots: renumber(moved) };
    pushSnap();
    drawTable(focusSel); drawTimeline(); drawPanel(); touch(); drawSummary();
  }

  function select(i) { sb().sel = i; drawTable(); drawTimeline(); drawPanel(); }

  function mkSelect(id, label, items, value, onchange, emptyLabel = "(chưa chọn)") {
    const vals = items.map((x) => x.value);
    const list = value && !vals.includes(value) ? [...items, { value, label: `${value} (không có trong danh sách)` }] : items;
    return h("div", {}, h("label", { class: "lbl", htmlFor: id }, label),
      h("select", { id, onchange: (e) => onchange(e.target.value) }, [{ value: "", label: emptyLabel }, ...list].map((x) => h("option", { value: x.value, selected: x.value === (value || "") }, x.label))));
  }

  let issuesBox = null, countEl = null, moodEl = null;
  function drawPanel() {
    panel.textContent = "";
    const i = sb().sel, s = sb().shots.shots[i];
    if (!s) { panel.append(h("p", { class: "muted" }, "Chưa có cảnh. Bấm “+ Thêm cảnh”.")); return; }
    const edit = (k, v, immediateHist = true) => {
      sb().shots = { ...sb().shots, shots: setField(sb().shots.shots, i, k, v) };
      if (immediateHist) pushSnap(); else pushSnapDebounced();
      touch(); drawTimeline(); drawTable(); drawSummary(); updateCount();
    };
    const tf = textField(s);
    const ta = h("textarea", { id: "text", rows: 3, value: s[tf] || "", "aria-describedby": "count" });
    const simSub = h("div", { class: "sub-sim", style: subtitlePreviewStyle(szMode) });
    const paintSim = (txt) => {
      const words = (txt || "").trim().split(/\s+/).filter(Boolean).slice(0, 6);
      simSub.textContent = "";
      if (!words.length) { simSub.hidden = true; return; }
      simSub.hidden = false;
      const mid = Math.min(1, words.length - 1);
      words.forEach((w, idx) => {
        if (idx > 0) simSub.append(" ");
        simSub.append(idx === mid ? h("b", {}, w) : w);
      });
    };
    paintSim(s[tf] || "");
    ta.addEventListener("input", () => { edit(tf, ta.value, false); paintSim(ta.value); });
    countEl = h("div", { id: "count", class: "faint", role: "status" });
    const dur = h("input", { type: "number", id: "dur", min: "1", max: "6", step: "0.1", value: String(s.dur) });
    dur.addEventListener("input", () => { const v = parseFloat(dur.value); if (!Number.isNaN(v)) edit("dur", v, false); });
    const availTypes = (opt.types || []).filter((t) => {
      if (t === "broll") return (opt.broll && opt.broll.length) || (opt.skus && opt.skus.length);
      return true;
    });
    const typeSel = mkSelect("type", "Loại cảnh", availTypes.map((t) => ({ value: t, label: TYPE_NAMES[t] || t })), s.type, (v) => { edit("type", v); drawPanel(); });
    typeSel.querySelector("option[value='']").remove();
    const fields = [typeSel, h("div", {}, h("label", { class: "lbl", htmlFor: "dur" }, "Số giây (1–6)"), dur)];
    moodEl = null;
    if (emotion) {
      moodEl = mkSelect("mood", "Cảm xúc giọng", Object.entries(MOOD_NAMES).map(([value, label]) => ({ value, label })), s.mood, (v) => edit("mood", v), "(không)");
      moodEl.hidden = !shotText(s).trim();   // cảnh không có lời thì không có gì để gắn cảm xúc; updateCount cập nhật khi gõ
      fields.push(moodEl);
    }

    // Preview 9:16 + mô phỏng phụ đề + Safe-Zone SVG toggle
    const mediaBox = h("div", { class: "player-frame", style: "width:200px" });
    const mediaSlot = h("div", { class: "slot", style: "width:100%;height:100%;border-radius:0;font-size:13px;text-align:center;padding:8px" }, "Không dùng keyframe");
    const szHost = h("div", {});
    szHost.innerHTML = safeZoneOverlayHtml(szMode);
    mediaBox.append(mediaSlot, simSub, szHost);

    const kfPose = poseOf(s.keyframe);
    if (["talk", "action", "library"].includes(s.type)) {
      fields.push(mkSelect("pose", "Tư thế (keyframe)", opt.poses.map((p) => ({ value: p.name, label: `${p.name}${p.has_keyframe ? "" : " · chờ keyframe"}` })), s.keyframe, (v) => { edit("keyframe", v); drawPanel(); }));
      mediaSlot.textContent = kfPose && kfPose.keyframe ? "" : "Chờ keyframe";
      if (kfPose && kfPose.keyframe) getKf(kfPose.keyframe).then((im) => { if (im && im.data_url) { mediaSlot.textContent = ""; mediaSlot.append(h("img", { src: im.data_url, alt: `Keyframe ${kfPose.name}` })); } });
    }
    if (s.type === "action" || s.type === "library") {
      fields.push(mkSelect("action", "Hành động", opt.actions.filter((a) => a.type === s.type).map((a) => ({ value: a.name, label: `${a.label || a.name} (${a.name}) · ≤${a.max_s}s${a.has_clip ? " [0s GPU]" : a.status === "tested" ? "" : " · mới"}` })), s.action, (v) => edit("action", v)));
    }
    if (s.type === "insert") fields.push(mkSelect("ref", "Ảnh sản phẩm (ref)", opt.refs.map((r) => ({ value: r, label: r })), s.ref, (v) => edit("ref", v)));
    if (s.type === "broll") {
      const bList = opt.broll || [];
      if (bList.length) {
        fields.push(mkSelect("broll-clip", "Clip B-roll (không chọn = dùng ảnh SKU)", bList.map((b) => ({ value: b.slug, label: `${b.label || b.slug} (${b.dur || 0}s)` })), s.broll || "", (v) => {
          edit("broll", v);
          drawPanel();
        }, "Ảnh SKU chuyển động 1080p"));
      }
      if (!s.broll) {
        fields.push(mkSelect("broll-sku", "Ảnh SKU sắc nét", (opt.skus || []).map((k) => ({ value: k, label: k })), s.sku || ((opt.skus || [])[0] || ""), (v) => edit("sku", v), "(SKU chính)"));
        fields.push(mkSelect("broll-move", "Chuyển động SKU", [
          { value: "zoom_in", label: "Phóng nhẹ vào (Zoom in)" },
          { value: "zoom_out", label: "Thu nhẹ ra (Zoom out)" },
          { value: "pan", label: "Lia ngang (Pan)" },
          { value: "hold", label: "Giữ tĩnh nét" },
        ], s.move || "zoom_in", (v) => edit("move", v), "Phóng nhẹ vào"));
        const skuRel = `products/${pid}/refs/${s.sku || (opt.skus && opt.skus[0]) || "main"}.png`;
        getKf(skuRel).then((im) => { if (im && im.data_url) { mediaSlot.textContent = ""; mediaSlot.append(h("img", { src: im.data_url, alt: "SKU B-roll", style: "background:#fff" })); } else mediaSlot.textContent = "SKU 1080p Motion"; });
      } else {
        const hit = bList.find((x) => x.slug === s.broll);
        if (hit && hit.url) {
          mediaSlot.textContent = "";
          mediaSlot.append(h("video", { src: hit.url, controls: true, muted: true, playsinline: true }));
        } else {
          mediaSlot.textContent = `B-roll: ${s.broll}`;
        }
      }
    }

    const szBar = h("div", { class: "sz-bar", role: "group", "aria-label": "Lớp phủ vùng an toàn 9:16" },
      SAFE_ZONE_MODES.map((m) => h("button", {
        type: "button", class: "sz-btn", "aria-pressed": szMode === m.id ? "true" : "false",
        onclick: () => { szMode = m.id; drawPanel(); },
      }, m.label)));

    const prevCol = h("div", { class: "col", style: "gap:8px;width:200px;flex:none" }, mediaBox, szBar);
    issuesBox = h("div", { class: "col", id: "shot-issues", style: "gap:6px" });
    const hint = h("input", { type: "text", id: "hint", placeholder: "Gợi ý cho Claude, ví dụ: ngắn hơn, bớt quảng cáo", "aria-label": "Gợi ý cho Claude" });
    const ask1 = h("button", { type: "button", class: "btn", id: "rewrite", disabled: busy, onclick: () => rewrite(s.id, hint.value) }, "Nhờ Claude sửa");
    const del = h("button", { type: "button", class: "btn-ghost", id: "del", onclick: () => remove(i) }, "Xóa cảnh");
    panel.append(
      h("h2", {}, `Cảnh ${s.id}`),
      h("div", { class: "row wrap", style: "align-items:flex-start;gap:16px" }, prevCol,
        h("div", { class: "grow col", style: "min-width:260px" }, h("div", {}, h("label", { class: "lbl", htmlFor: "text" }, s.type === "talk" ? "Lời thoại (nhân vật nói)" : "Lời đọc (vo)"), ta), countEl,
          h("div", { class: "grid", style: "grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px" }, fields))),
      issuesBox,
      h("div", { class: "row wrap" }, hint, ask1, del));
    hint.parentElement.firstChild.style.flex = "1";
    updateCount(); drawIssues();
  }

  function updateCount() {
    const s = sb().shots.shots[sb().sel];
    if (!s || !countEl) return;
    if (moodEl) moodEl.hidden = !shotText(s).trim();
    const t = shotText(s), n = syllables(t), r = rate(n, s.dur), max = opt.limits.rate_max;
    countEl.textContent = `${n} âm tiết · ${fmt(r)} âm tiết/giây (tối đa ${fmt(max)})` + (s.type === "talk" ? ` · nói tối đa ${fmt(opt.limits.talk_max)} giây` : "");
    countEl.style.color = r > max ? "var(--badfg)" : "";
    countEl.style.fontWeight = r > max ? "800" : "";
  }

  function drawIssues() {
    const s = sb().shots.shots[sb().sel];
    if (!issuesBox || !s) return;
    issuesBox.textContent = "";
    for (const it of groups().byShot[s.id] || []) {
      if (it.level === "error") issuesBox.append(h("div", { class: "alert", role: "alert" }, it.msg));
      else if (it.level === "warn") issuesBox.append(h("div", { class: "alert warn" }, it.msg));
      else issuesBox.append(h("div", {}, h("span", { class: "chip warn" }, "chờ keyframe"), " ", h("span", { class: "faint" }, "Vẫn lưu được; tạo bằng lệnh ở phần tóm tắt.")));
    }
  }

  function drawSave() {
    const b = sb().issues.blocking, v = vidIn.value.trim();
    let why = "";
    if (busy) why = "Đang chờ Claude xong việc.";
    else if (!isSlug(v)) why = "Mã video chỉ gồm chữ thường không dấu, số và dấu gạch ngang.";
    else if (b.length) why = `Không lưu được: còn ${b.length} lỗi. ${b[0].msg}`;
    else if (pending) why = "Đang kiểm tra…";
    saveBtn.disabled = !!why;
    // ④ chỉ mở khi đã có video trên đĩa (vừa lưu ở đây, hoặc mở từ danh sách); trước đây khóa mãi sau khi lưu
    wiz.blocked = !(ctx.state.video || sb().savedVid); wiz.refresh();
    reason.textContent = why || (sb().issues.keyframe.length ? "Lưu được; còn cảnh chờ keyframe." : "Sẵn sàng lưu.");
    reason.style.color = b.length ? "var(--badfg)" : "";
  }
  vidIn.addEventListener("input", () => { sb().vid = vidIn.value.trim(); drawSave(); });

  // ---------- sửa cấu trúc ----------
  addBtn.addEventListener("click", () => {
    const pose = (opt.poses.find((p) => p.has_keyframe) || opt.poses[0] || {}).name || "";
    sb().shots = { ...sb().shots, shots: addShot(sb().shots.shots, pose) };
    sb().sel = sb().shots.shots.length - 1;
    pushSnap();
    drawTable(); drawTimeline(); drawPanel(); touch(); drawSummary();
    panel.querySelector("#text").focus();
  });
  function remove(i) {
    sb().shots = { ...sb().shots, shots: removeShot(sb().shots.shots, i) };
    sb().sel = Math.min(sb().sel, sb().shots.shots.length - 1);
    pushSnap();
    drawTable(); drawTimeline(); drawPanel(); touch(); drawSummary();
  }

  // ---------- việc Claude ----------
  function setBusy(b) {
    busy = b; regen.disabled = b || fromVideo; addBtn.disabled = b;
    syncHistBtns();
    // Khóa cả vùng sửa khi Claude đang chạy: sửa lúc này sẽ bị kết quả của Claude ghi đè (review B1).
    work.inert = b; work.style.opacity = b ? "0.6" : "";
    const r = panel.querySelector("#rewrite"); if (r) r.disabled = b;
    if (sbRef) drawSave();
  }

  async function rewrite(shotId, hint) {
    if (busy) return;
    showErr(""); setBusy(true);
    try {
      const r = await api.rewrite_shot(pid, sb().shots, shotId, hint);
      if (r.error) { showErr(r.error.message); return; }
      const res = await ctx.poll(r.job, { host: jobhost, label: `Claude đang sửa cảnh ${shotId}` });
      if (!wiz.main.isConnected) return;
      if (res.state === "cancelled") { showErr("Đã hủy."); return; }
      if (res.state !== "done" || !res.result || res.result.error) { showErr((res.error && res.error.message) || (res.result && res.result.error && res.result.error.message) || "Claude chưa sửa được cảnh này. Thử lại."); return; }
      sb().shots = { ...sb().shots, shots: res.result.shots.shots };
      pushSnap();
      validate.cancel();
      const my = ++seq;   // kết quả kiểm tra cũ còn đang chạy sẽ thấy my !== seq và bị bỏ (review B3)
      const v = await api.validate(sb().shots, pid, plats());
      if (my !== seq || !wiz.main.isConnected) return;
      pending = false; if (!v.error) sb().issues = v;
      drawAll();
    } finally { if (wiz.main.isConnected) setBusy(false); }
  }

  async function generate() {
    if (fromVideo) return;   // video có sẵn: không bao giờ gọi write_storyboard
    showErr(""); setBusy(true); work.hidden = true;
    try {
      const r = await api.write_storyboard(pid, char, loc, st.angle, s3.patternId || null);
      if (r.error) { showErr(r.error.message); return; }
      const res = await ctx.poll(r.job, { host: jobhost, label: "Claude đang viết storyboard" });
      if (!wiz.main.isConnected) return;
      if (res.state === "cancelled") { showErr("Đã hủy."); return; }
      if (res.state !== "done") { showErr((res.error && res.error.message) || "Không viết được storyboard. Thử lại."); return; }
      const d = res.result;
      const v = await api.validate(d.shots, pid);
      st.sb = { key, shots: d.shots, vid: d.vid, sel: 0, platforms: ["tiktok"], angleSig: angleSig(st.angle), issues: v.error ? { blocking: d.blocking, keyframe: d.keyframe, warn: d.warn, facts: [] } : v, warning: d.warning };
      sbRef = st.sb; start();
    } finally { if (wiz.main.isConnected) { setBusy(false); if (sbRef) work.hidden = false; } }
  }

  regen.addEventListener("click", async () => {
    if (busy || fromVideo) return;
    if (sbRef && !(await ask(ctx, { title: "Viết lại storyboard từ đầu?", lines: ["Mọi chỉnh sửa hiện tại sẽ mất. Bản đã lưu trên đĩa không bị đụng tới."], ok: "Viết lại", cancel: "Giữ bản này" }))) return;
    generate();
  });

  // ---------- lưu ----------
  async function save() {
    if (!sbRef || busy || saving || saveBtn.disabled) return;
    saving = true; saveBtn.disabled = true;
    try {
      const v = vidIn.value.trim();
      const shots = { ...sb().shots, id: v };
      saved.hidden = true; showErr("");
      let r = await api.save_shots(v, shots, false, plats());
      if (r.exists) {
        if (!(await ask(ctx, { title: `Video ${v} đã có`, lines: ["Ghi đè sẽ thay shots.json hiện có. Bản cũ được giữ lại cùng thư mục thành shots.<ngày giờ>.bak.json."], ok: "Ghi đè", cancel: "Đổi mã khác" }))) { vidIn.focus(); return; }
        r = await api.save_shots(v, shots, true, plats());
      }
      if (r.error) { showErr(r.error.message); return; }
      sb().shots = shots; sb().savedVid = v;
      if (r.pace) shots.pace = r.pace; else delete shots.pace;   // server giữ nhịp của file (⑤ có thể đã đổi)
      // ④⑤ phải làm trên video vừa lưu, không phải video mở từ danh sách trước đó
      ctx.state.video = null; ctx.state.kf = null; ctx.state.render = null;
      saved.textContent = `Đã lưu ${r.path}`; saved.hidden = false;
      ctx.markSaved(); ctx.toast("Đã lưu storyboard");
    } finally {
      saving = false;
      if (wiz.main.isConnected && sbRef) drawSave();
    }
  }
  saveBtn.addEventListener("click", save);
  const onSave = () => { if (!wiz.main.isConnected) { document.removeEventListener("ugc:save", onSave); return; } save(); };
  document.addEventListener("ugc:save", onSave);

  function drawAll() { drawSummary(); drawTimeline(); drawTable(); drawPanel(); drawSave(); }

  function start() {
    work.hidden = false; regen.disabled = fromVideo;
    hist = createHistory(sb().shots.shots);
    syncHistBtns();
    if (fromVideo && hlId == null) hlId = (sb().shots.shots[sb().sel] || {}).id || null;
    vidIn.value = sb().vid || "";
    stale.hidden = true;
    if (fromVideo) {
      stale.hidden = false;
      stale.textContent = "Đang sửa video có sẵn. Lưu sẽ ghi đè shots.json (bản cũ được giữ thành .bak.json); không tự render — sau khi lưu hãy render lại cảnh đã đổi.";
    } else if (sb().angleSig !== angleSig(st.angle)) {
      stale.hidden = false; stale.textContent = "Hướng kể đã đổi so với storyboard này. Bấm “Viết lại từ đầu” nếu muốn viết theo hướng mới.";
    }
    if (sb().warning) showErr(sb().warning);
    const facts = sb().issues.facts || [];
    wiz.aside.textContent = "";
    wiz.aside.append(h("p", {}, "Facts của sản phẩm để đối chiếu lời thoại:"), h("ul", { style: "padding-left:18px;margin:6px 0" }, facts.map((f) => h("li", { style: "overflow-wrap:anywhere" }, f))));
    drawAll();
    if (fromVideo) {
      const row = tbody.querySelector("tr.hl");
      if (row && row.scrollIntoView) row.scrollIntoView({ block: "center" });
    }
  }

  if (st.sb) { sbRef = st.sb; start(); }
  else generate();
}
