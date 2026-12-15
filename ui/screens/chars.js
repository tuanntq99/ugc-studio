import { esc } from "../esc.js";
import { poll } from "../poll.js";
import { fmtNum } from "../format.js";
import { ask } from "../lib/dialog.js";
import { clearImageCache, loadImage } from "../lib/img.js";
import { speedText, voiceMeta, consentFrom, nameError, lockLine, dirty, trialHint, moodBlock } from "../lib/voicefmt.js";
import {
  slugifyCharId,
  charCreateReady,
  viewSummary,
  hasLockedVoice,
  groupKeyframes,
} from "../lib/charfmt.js";

/** Màn Nhân vật & Giọng: quản lý nhân vật (tạo mới, sửa, ảnh nhiều hướng, bối cảnh, keyframe) + thư viện giọng. */
const CSS = `<style>
  .vc-grid{display:grid;grid-template-columns:236px 1fr;gap:20px;align-items:start}
  @media(max-width:860px){.vc-grid{grid-template-columns:1fr}}
  .vc-char{display:flex;align-items:center;gap:10px;width:100%;text-align:left;background:none;border:0;border-radius:12px;padding:8px 10px;min-height:48px;font:inherit;color:inherit;cursor:pointer}
  .vc-char[aria-current="true"]{background:var(--surf2);font-weight:700}
  .vc-av{width:34px;height:34px;border-radius:10px;background:var(--surf2);overflow:hidden;flex:0 0 auto;display:grid;place-items:center;font-weight:700;font-size:13px;color:var(--muted)}
  .vc-av img{width:100%;height:100%;object-fit:cover;display:block}
  .vc-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap;border-top:1px solid var(--line);padding:12px 0;min-height:56px}
  .vc-row:first-child{border-top:0}
  .vc-name{font-weight:700}
  .ch-vgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px}
  .ch-vcard{border:1px solid var(--line);border-radius:12px;padding:10px;display:flex;flex-direction:column;gap:8px;background:var(--bg)}
  .ch-vframe{aspect-ratio:3/4;border-radius:8px;background:var(--surf2);overflow:hidden;display:grid;place-items:center;color:var(--muted);font-size:12px}
  .ch-vframe img{width:100%;height:100%;object-fit:cover;display:block;cursor:pointer}
  .ch-locs{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px}
  .ch-lcard{border:1px solid var(--line);border-radius:12px;padding:10px;display:flex;gap:10px;align-items:center}
  .ch-limg{width:56px;height:74px;border-radius:8px;background:var(--surf2);overflow:hidden;flex:0 0 auto;display:grid;place-items:center;font-size:11px;color:var(--muted)}
  .ch-limg img{width:100%;height:100%;object-fit:cover;display:block;cursor:pointer}
  .ch-kgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px}
  .ch-kcard{border:1px solid var(--line);border-radius:10px;padding:8px;display:flex;flex-direction:column;gap:6px}
  .ch-kframe{aspect-ratio:9/16;border-radius:6px;background:var(--surf2);overflow:hidden;display:grid;place-items:center;color:var(--muted);font-size:11px}
  .ch-kframe img{width:100%;height:100%;object-fit:cover;display:block;cursor:pointer}
  input[type=range]{width:220px;accent-color:var(--pri)}
</style>`;

let audio = null;
async function play(ctx, kind, rel, cid) {
  if (audio) { audio.pause(); audio = null; }
  const r = await ctx.api.audio_data(kind, rel ?? null, cid ?? null);
  if (!r || r.error) { ctx.toast(r && r.error ? r.error.message : "Không mở được âm thanh"); return; }
  audio = new Audio(r.data_url);
  audio.play().catch(() => ctx.toast("Không phát được âm thanh"));
}

export async function render(ctx, el) {
  const lib = await ctx.api.voice_library();
  if (!el.isConnected) return;
  el.innerHTML = `<div class="page">${CSS}<h1>Nhân vật &amp; Giọng</h1><div id="vc-body"></div><div id="vc-job"></div></div>`;
  const body = el.querySelector("#vc-body");
  if (!lib || lib.error) {
    body.innerHTML = `<div class="alert" role="alert">${esc(lib && lib.error ? lib.error.message : "Không đọc được thư viện giọng")}</div>`;
    return;
  }
  const initialCid = lib.chars.length
    ? (ctx.voiceChar && lib.chars.some((c) => c.id === ctx.voiceChar) ? ctx.voiceChar : lib.chars[0].id)
    : null;
  const st = {
    lib,
    cid: initialCid,
    tab: "views",
    chDetail: null,
    editingInfo: false,
    cv: null,
    cur: null,
    trial: null,
    moodTrial: null,
    moodErr: "",
    line: "",
    busy: false,
    msg: "",
    jobHost: el.querySelector("#vc-job"),
  };
  await loadChar(ctx, st);
  if (!el.isConnected) return;
  draw(ctx, body, st);
}

async function loadChar(ctx, st) {
  st.trial = null;
  st.moodTrial = null;
  st.moodErr = "";
  st.msg = "";
  st.editingInfo = false;
  if (!st.cid) {
    st.cv = null;
    st.cur = null;
    st.chDetail = null;
    st.line = "";
    return;
  }
  const [vr, dr] = await Promise.all([ctx.api.voice_char(st.cid), ctx.api.get_char(st.cid)]);
  st.cv = vr && !vr.error ? vr : null;
  st.chDetail = dr && !dr.error ? dr : null;
  st.cur = st.cv ? { pick: st.cv.pick, speed: st.cv.speed } : null;
  st.line = st.cv ? st.cv.default_line : "";
}

async function refresh(ctx, body, st) {
  const lib = await ctx.api.voice_library();
  if (lib && !lib.error) st.lib = lib;
  if (st.cid && !st.lib.chars.some((c) => c.id === st.cid)) {
    st.cid = st.lib.chars.length ? st.lib.chars[0].id : null;
  } else if (!st.cid && st.lib.chars.length) {
    st.cid = st.lib.chars[0].id;
  }
  const keep = { line: st.line, trial: st.trial, moodTrial: st.moodTrial, msg: st.msg, cur: st.cur };
  await loadChar(ctx, st);
  if (st.cv && keep.cur) st.cur = keep.cur;
  st.line = keep.line || st.line;
  st.moodTrial = keep.moodTrial;
  st.trial = keep.trial;
  st.msg = keep.msg;
  draw(ctx, body, st);
}

function hydrateImages(ctx, rootEl) {
  rootEl.querySelectorAll("[data-img-rel]").forEach((box) => {
    const rel = box.dataset.imgRel;
    if (!rel) return;
    loadImage(ctx.api, rel, box.dataset.imgRoot || "data").then((im) => {
      if (!box.isConnected || !im || !im.data_url) return;
      box.innerHTML = "";
      const img = document.createElement("img");
      img.src = im.data_url;
      img.alt = box.dataset.imgAlt || "";
      box.append(img);
    });
  });
}

function draw(ctx, body, st) {
  const ch = st.cid ? st.lib.chars.find((c) => c.id === st.cid) || st.lib.chars[0] || null : null;
  if (ch && ch.id !== st.cid) st.cid = ch.id;
  const cv = st.cv;
  const det = st.chDetail;
  const locked = hasLockedVoice(cv);
  const lockedName = locked ? cv.name : null;
  const mb = moodBlock(cv, st.moodTrial);
  const isDirty = locked && st.cur && (dirty(cv, st.cur) || (st.cur.pick === "emotion" && mb.state === "new"));
  const hint = trialHint(st.lib.trial_hint_s || 170);
  const dis = st.busy ? " disabled" : "";
  const rows = st.lib.voices.map((v) => {
    const mine = ch && v.name === lockedName;
    const actions = !ch
      ? ""
      : mine
        ? `<span class="chip">${esc(ch.name)} đang dùng</span>`
        : `<button type="button" class="btn-ghost btn-sm" data-k="trial"${dis}>Đọc thử</button><button type="button" class="btn-sm" data-k="lock"${dis}>Khóa cho ${esc(ch.name)}</button>`;
    return `<div class="vc-row" data-v="${esc(v.name)}">
      <button type="button" class="btn-ghost btn-sm" data-k="play" aria-label="Nghe câu mẫu ${esc(v.name)}">▶</button>
      <div class="grow col" style="gap:2px"><span class="vc-name">${esc(v.name)}</span><span class="faint">${esc(voiceMeta(v))}</span></div>
      ${actions}
    </div>`;
  }).join("");

  const charNav = st.lib.chars.length
    ? st.lib.chars.map((c) => `
      <button type="button" class="vc-char" data-c="${esc(c.id)}" aria-current="${c.id === st.cid}">
        <span class="vc-av" ${c.thumb ? `data-img-rel="${esc(c.thumb)}" data-img-alt="${esc(c.name)}"` : ""}>${esc(String(c.name || c.id).charAt(0).toUpperCase())}</span>
        <span class="grow" style="overflow-wrap:anywhere">${esc(c.name)}</span>
      </button>`).join("")
    : `<p class="faint" style="padding:8px 4px">Chưa có nhân vật nào.</p>`;

  const voiceLibHtml = `<section class="card col" aria-labelledby="lb-h">
      <div class="row" style="align-items:center"><h2 id="lb-h" class="grow">Thư viện giọng</h2><button type="button" class="btn-ghost" id="add">+ Thêm giọng mẫu</button></div>
      ${rows ? `<div>${rows}</div>` : `<div class="drop"><p class="muted">Chưa có giọng mẫu nào.</p></div>`}
      ${ch ? `<div class="col" style="gap:4px"><label class="lbl" for="line">Câu đọc thử</label><input type="text" id="line" maxlength="300" value="${esc(st.line)}"></div>
        <p class="faint">Đọc thử: ${esc(hint)}, có thể Hủy. Không ghi gì vào nhân vật cho tới khi bấm Khóa.</p>
        <div id="trial-msg">${st.msg}</div>`
        : `<p class="faint">Bạn có thể nghe hoặc thêm giọng mẫu trước khi tạo nhân vật.</p>`}
    </section>`;

  const voiceCombined = `${voiceLockedHtml(ch, cv, locked, lockedName, mb, isDirty, st)}${voiceLibHtml}`;
  const mainCols = ch ? charSectionHtml(ch, det, st, voiceCombined, locked, lockedName) : `${emptyCharsHtml()}${voiceLibHtml}`;

  body.innerHTML = `<div class="vc-grid">
    <nav class="card col" aria-label="Nhân vật" style="padding:10px;gap:8px">
      <button type="button" class="btn btn-sm" id="add-char" style="width:100%">+ Thêm nhân vật</button>
      ${charNav}
      <p class="faint" style="padding:2px 4px">Nhân vật lưu ở thư mục chars/.</p>
    </nav>
    <div class="col" style="gap:20px">
      ${mainCols}
    </div></div>`;

  hydrateImages(ctx, body);
  wire(ctx, body, st, ch);
}

function emptyCharsHtml() {
  return `<section class="card col" id="ch-empty" aria-labelledby="ch-empty-h">
    <h2 id="ch-empty-h">Chưa có nhân vật nào</h2>
    <p class="muted">Thư mục <code>chars/</code> đang trống. Hãy thêm nhân vật đầu tiên kèm ảnh gương mặt để bắt đầu tạo kịch bản và video, hoặc thêm giọng mẫu ở Thư viện bên dưới.</p>
    <div><button type="button" class="btn" id="add-char-2">+ Thêm nhân vật</button></div>
  </section>`;
}

function charSectionHtml(ch, det, st, voiceCombinedHtml, locked, lockedName) {
  if (!det) {
    return `<section class="card col" aria-labelledby="ch-views-h"><h2 id="ch-views-h">${esc(ch.name)}</h2><div class="alert" role="alert">Không đọc được hồ sơ nhân vật.</div></section>`;
  }
  const vs = viewSummary(det.views);
  const mediaCount = (det.locations || []).length + (det.keyframes || []).length;
  const tabBar = `<div class="tabs" role="tablist" aria-label="Mục hồ sơ nhân vật">
    <button type="button" class="tab" role="tab" data-tab="views" aria-selected="${st.tab === "views"}">Ảnh các hướng (${vs.present}/${vs.total})</button>
    <button type="button" class="tab" role="tab" data-tab="media" aria-selected="${st.tab === "media"}">Bối cảnh &amp; Khung đầu (${mediaCount})</button>
    <button type="button" class="tab" role="tab" data-tab="voice" aria-selected="${st.tab === "voice"}">Giọng nói${locked ? ` · ${esc(lockedName || "đã khóa")}` : " (chưa khóa)"}</button>
  </div>`;

  const viewsHtml = det.views.map((v) => `
    <div class="ch-vcard" data-vkey="${esc(v.key)}">
      <div class="ch-vframe" ${v.exists && v.rel ? `data-img-rel="${esc(v.rel)}" data-img-alt="${esc(v.label)}" data-preview-title="${esc(v.label)}"` : ""}>${v.exists ? "Đang tải…" : "Chưa có"}</div>
      <div class="col" style="gap:2px"><span class="vc-name">${esc(v.label)}</span>${v.primary ? `<span class="faint">Gương mặt gốc</span>` : ""}</div>
      <div class="row wrap" style="gap:6px">
        ${!v.extra ? `<button type="button" class="btn-ghost btn-sm grow" data-vset="${esc(v.key)}">${v.exists ? "Đổi ảnh" : "+ Thêm ảnh"}</button>` : ""}
        ${v.exists && !v.primary && !v.extra ? `<button type="button" class="btn-ghost btn-sm" data-vdel="${esc(v.key)}" aria-label="Xóa ảnh ${esc(v.label)}">Xóa</button>` : ""}
      </div>
    </div>`).join("");

  const locsHtml = det.locations.length
    ? `<div class="ch-locs">${det.locations.map((l) => `
      <div class="ch-lcard" data-loc="${esc(l.id)}">
        <div class="ch-limg" ${l.exists && l.ref ? `data-img-rel="${esc(l.ref)}" data-img-alt="${esc(l.id)}" data-preview-title="Bối cảnh: ${esc(l.id)}"` : ""}>${l.exists ? "…" : "Trống"}</div>
        <div class="grow col" style="gap:4px;min-width:0">
          <span class="vc-name">${esc(l.id)}</span>
          <span class="faint" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(l.prompt || "Chưa có mô tả")}</span>
          <div><button type="button" class="btn-ghost btn-sm" data-lset="${esc(l.id)}">Đổi ảnh</button></div>
        </div>
      </div>`).join("")}</div>`
    : `<p class="faint">Chưa có bối cảnh nào. Thêm ít nhất 1 ảnh bối cảnh để ghép khung đầu khi tạo video.</p>`;

  const groups = groupKeyframes(det.keyframes);
  const kfHtml = groups.length
    ? groups.map((g) => `
      <div class="col" style="gap:8px">
        <span class="lbl">${esc(g.label)}</span>
        <div class="ch-kgrid">${g.items.map((k) => `
          <div class="ch-kcard">
            <div class="ch-kframe" data-img-rel="${esc(k.rel)}" data-img-alt="${esc(k.pose)}" data-preview-title="${esc(g.label)} · ${esc(k.pose)}">…</div>
            <span class="faint" style="overflow-wrap:anywhere">${esc(k.pose)}</span>
          </div>`).join("")}</div>
      </div>`).join("")
    : `<p class="faint">Chưa có khung đầu nào được tạo cho nhân vật này.</p>`;

  const sheetsHtml = det.sheets && det.sheets.length
    ? `<div class="col" style="gap:8px"><span class="lbl">Bảng tổng hợp (sheet)</span>
        <div class="ch-kgrid">${det.sheets.map((s) => `
          <div class="ch-kcard">
            <div class="ch-kframe" data-img-rel="${esc(s.rel)}" data-img-alt="${esc(s.name)}" data-preview-title="Sheet · ${esc(s.name)}">…</div>
            <span class="faint" style="overflow-wrap:anywhere">${esc(s.name)}</span>
          </div>`).join("")}</div></div>`
    : "";

  const editForm = st.editingInfo ? `
    <div class="col" id="ch-edit-form" style="gap:10px;padding:12px;border:1px solid var(--line);border-radius:12px">
      <div class="row wrap" style="gap:12px">
        <div class="grow"><label class="lbl" for="ch-e-name">Tên hiển thị</label><input type="text" id="ch-e-name" maxlength="80" value="${esc(det.name)}"></div>
        <div style="width:160px"><label class="lbl" for="ch-e-gender">Giới tính</label>
          <select id="ch-e-gender"><option value="female"${det.gender === "female" ? " selected" : ""}>Nữ (she/her)</option><option value="male"${det.gender === "male" ? " selected" : ""}>Nam (he/his)</option></select></div>
      </div>
      <div><label class="lbl" for="ch-e-look">Mô tả ngoại hình (prompt tiếng Anh)</label><textarea id="ch-e-look" rows="2" maxlength="600">${esc(det.look)}</textarea></div>
      <div><label class="lbl" for="ch-e-keep">Đặc điểm giữ xuyên suốt (keep)</label><input type="text" id="ch-e-keep" maxlength="400" value="${esc(det.identity.keep || "")}"></div>
      <div><label class="lbl" for="ch-e-note">Ghi chú</label><input type="text" id="ch-e-note" maxlength="200" value="${esc(det.note || "")}"></div>
      <div id="ch-e-msg"></div>
      <div class="row" style="gap:8px;justify-content:flex-end">
        <button type="button" class="btn-ghost btn-sm" id="ch-e-cancel">Hủy</button>
        <button type="button" class="btn btn-sm" id="ch-e-save">Lưu thông tin</button>
      </div>
    </div>` : "";

  const tabBody = st.tab === "views"
    ? `<div class="col" style="gap:8px"><span class="lbl">Ảnh nhân vật theo các hướng (bấm vào ảnh để phóng to)</span><div class="ch-vgrid">${viewsHtml}</div></div>`
    : st.tab === "media"
      ? `<div class="col" style="gap:14px">
          <div class="col" style="gap:8px">
            <div class="row" style="align-items:center"><span class="lbl grow">Bối cảnh quay</span><button type="button" class="btn-ghost btn-sm" id="add-loc">+ Thêm bối cảnh</button></div>
            ${locsHtml}
          </div>
          <div class="col" style="gap:8px"><span class="lbl">Khung đầu đã ghép</span>${kfHtml}${sheetsHtml}</div>
        </div>`
      : `<div class="col" style="gap:16px">${voiceCombinedHtml}</div>`;

  return `<section class="card col" aria-labelledby="ch-views-h">
    <div class="row wrap" style="align-items:center;gap:8px">
      <h2 id="ch-views-h" class="grow">${esc(det.name)}</h2>
      <span class="chip">${det.gender === "male" ? "Nam" : "Nữ"}</span>
      <span class="chip">${esc(det.id)}</span>
      <span class="chip" id="ch-view-count">${vs.present}/${vs.total} hướng</span>
      <button type="button" class="btn-ghost btn-sm" id="ch-edit-btn">${st.editingInfo ? "Đóng sửa" : "Sửa thông tin"}</button>
    </div>
    ${det.note ? `<p class="muted">${esc(det.note)}</p>` : ""}
    ${det.look ? `<details class="faint"><summary style="cursor:pointer">Prompt ngoại hình (tiếng Anh)</summary><p style="margin-top:4px">${esc(det.look)}</p></details>` : ""}
    ${editForm}
    ${tabBar}
    ${tabBody}
  </section>`;
}

function voiceLockedHtml(ch, cv, locked, lockedName, mb, isDirty, st) {
  if (!cv) {
    return `<section class="card col" aria-labelledby="lk-h"><h2 id="lk-h">Giọng đang khóa</h2><div class="alert" role="alert">Không đọc được giọng của nhân vật này.</div></section>`;
  }
  if (!locked) {
    return `<section class="card col" aria-labelledby="lk-h"><h2 id="lk-h">Giọng đang khóa</h2>
      <p class="muted" id="lk-none" role="status">Nhân vật này chưa khóa giọng. Chọn một giọng ở Thư viện giọng bên dưới rồi bấm <strong>Khóa cho ${esc(ch.name)}</strong>.</p>
    </section>`;
  }
  return `<section class="card col" aria-labelledby="lk-h"><h2 id="lk-h">Giọng đang khóa</h2>
    <div class="row wrap" style="gap:12px;align-items:center">
      <div class="grow col" style="gap:2px"><span class="vc-name">${esc(lockedName || cv.ref_wav.split("/").pop())}</span>
      <span class="faint">${esc(cv.consent || (st.lib.voices.find((v) => v.name === lockedName) || {}).consent || "")}</span>
      <span class="muted">“${esc(cv.ref_text)}”</span></div>
      <button type="button" class="btn-ghost" id="lk-play">▶ Nghe mẫu</button></div>
    <fieldset style="border:0;padding:0;margin:0"><legend class="lbl">Kiểu giọng</legend><div class="seg">
      <label><input type="radio" name="pick" value="lively"${st.cur.pick === "lively" ? " checked" : ""}>Sống</label>
      <label><input type="radio" name="pick" value="short"${st.cur.pick === "short" ? " checked" : ""}>Gọn</label>
      <label><input type="radio" name="pick" value="emotion"${st.cur.pick === "emotion" ? " checked" : ""}>Theo cảm xúc</label></div></fieldset>
    ${st.cur.pick === "emotion" ? moodHtml(mb, cv, st) : ""}
    <div class="row wrap" style="gap:12px;align-items:center"><label class="lbl" for="spd">Tốc độ</label>
      <input type="range" id="spd" min="1" max="1.3" step="0.05" value="${st.cur.speed}"><output id="spd-o" for="spd">${speedText(st.cur.speed)}</output>
      <button type="button" class="btn-ghost btn-sm" id="spd-play"${st.trial ? "" : ' disabled title="Đọc thử một giọng trước"'}>▶ Nghe ở tốc độ này</button></div>
    <div class="row wrap" style="gap:8px;align-items:center">
      <button type="button" class="btn" id="sv"${isDirty ? "" : " disabled"}>Lưu kiểu và tốc độ</button>
      <button type="button" class="btn-ghost" id="rv"${cv.history ? "" : " disabled"}>Quay lại giọng trước</button>
      ${isDirty ? `<span class="chip warn" role="status">Có thay đổi chưa lưu</span>` : ""}</div>
    <div id="sv-msg"></div>
  </section>`;
}

/** Khối câu mẫu cảm xúc (chỉ vẽ khi chọn "Theo cảm xúc"). */
function moodHtml(mb, cv, st) {
  const texts = mb.state === "new" ? st.moodTrial.moods : cv.moods;
  const rows = mb.rows.map((r) => `<div class="row" style="gap:8px;align-items:baseline">
      <span class="vc-name">${esc(r.label)}</span>
      ${r.rel ? `<button type="button" class="btn-ghost btn-sm" data-mood="${esc(r.key)}" aria-label="Nghe câu mẫu ${esc(r.label)}">▶</button>` : `<span class="faint" title="Không có bản đọc cho câu này">—</span>`}
      <span class="faint">${esc((texts[r.key] || {}).text || "")}</span></div>`).join("");
  const has = mb.state === "ready" || mb.state === "new";
  return `<section class="col" id="mood-block" style="gap:8px" aria-label="Câu mẫu cảm xúc">
    <span class="lbl">Câu mẫu cảm xúc</span>
    ${has ? rows : `<p class="muted">Chưa có câu mẫu cho giọng này</p>`}
    ${mb.state === "new" ? `<span class="chip warn" role="status">Bản vừa tạo, chưa lưu</span>` : ""}
    <div class="row wrap" style="gap:8px;align-items:center"><button type="button" class="${has ? "btn-ghost" : "btn"}" id="mk"${st.busy ? " disabled" : ""}>${has ? "Tạo lại" : "Tạo câu mẫu cảm xúc · ~5 phút"}</button>
      ${has ? `<span class="faint">Mất khoảng 5 phút, có thể Hủy.</span>` : ""}</div>
    <div id="mood-err">${st.moodErr}</div></section>`;
}

function wire(ctx, body, st, ch) {
  const $ = (s) => body.querySelector(s);
  st.ctx = ctx;
  setTrialButtons(body, st);
  wireMsg(body, st);
  const openAddChar = () => addCharDialog(ctx, st, () => refresh(ctx, body, st));
  $("#add-char").addEventListener("click", openAddChar);
  const add2 = $("#add-char-2");
  if (add2) add2.addEventListener("click", openAddChar);

  body.querySelectorAll(".vc-char").forEach((b) => b.addEventListener("click", async () => {
    if (b.dataset.c === st.cid) return;
    st.cid = ctx.voiceChar = b.dataset.c;
    await loadChar(ctx, st);
    draw(ctx, body, st);
  }));
  body.querySelectorAll("[data-tab]").forEach((t) => t.addEventListener("click", () => {
    if (st.tab === t.dataset.tab) return;
    st.tab = t.dataset.tab;
    draw(ctx, body, st);
  }));
  const addVoiceBtn = $("#add");
  if (addVoiceBtn) addVoiceBtn.addEventListener("click", () => addDialog(ctx, st, () => refresh(ctx, body, st)));
  body.querySelectorAll(".vc-row").forEach((row) => {
    const name = row.dataset.v;
    row.querySelector('[data-k="play"]').addEventListener("click", () => play(ctx, "voice", name));
    const t = row.querySelector('[data-k="trial"]');
    if (t) t.addEventListener("click", () => trial(ctx, body, st, name));
    const l = row.querySelector('[data-k="lock"]');
    if (l && ch) l.addEventListener("click", async () => {
      const ok = await ask(ctx, {
        title: `Khóa giọng cho ${ch.name}?`,
        lines: [lockLine(st.cv && st.cv.name, name), "Giọng cũ vẫn giữ trong lịch sử, bấm Quay lại giọng trước để đổi lại."],
        ok: "Khóa",
      });
      if (!ok) return;
      st.moodTrial = null;
      const r = await ctx.api.voice_lock(st.cid, name);
      ctx.toast(r && r.error ? r.error.message : `Đã khóa ${name} cho ${ch.name}`);
      await refresh(ctx, body, st);
    });
  });

  if (!ch) return;
  const lineEl = $("#line");
  if (lineEl) lineEl.addEventListener("input", (e) => { st.line = e.target.value; });

  // Preview ảnh lớn khi click vào ảnh hướng, bối cảnh hoặc keyframe
  body.querySelectorAll("[data-preview-title]").forEach((box) => box.addEventListener("click", () => {
    if (box.dataset.imgRel) previewImageDialog(ctx, box.dataset.imgRel, box.dataset.previewTitle);
  }));

  // Thêm/đổi/xóa ảnh theo hướng
  body.querySelectorAll("[data-vset]").forEach((btn) => btn.addEventListener("click", async () => {
    const picked = await ctx.api.pick_images(false);
    if (!picked || picked.error) { if (picked && picked.error) ctx.toast(picked.error.message); return; }
    const imgs = picked.images || [];
    if (!imgs.length) return;
    const r = await ctx.api.set_char_view(st.cid, btn.dataset.vset, imgs[0].token);
    if (r && r.error) { ctx.toast(r.error.message); return; }
    clearImageCache();
    ctx.toast("Đã cập nhật ảnh nhân vật");
    await refresh(ctx, body, st);
  }));
  body.querySelectorAll("[data-vdel]").forEach((btn) => btn.addEventListener("click", async () => {
    const ok = await ask(ctx, { title: "Xóa ảnh góc này?", lines: ["Ảnh góc phụ sẽ bị xóa khỏi hồ sơ nhân vật."], ok: "Xóa" });
    if (!ok) return;
    const r = await ctx.api.delete_char_view(st.cid, btn.dataset.vdel);
    if (r && r.error) { ctx.toast(r.error.message); return; }
    clearImageCache();
    ctx.toast("Đã xóa ảnh góc phụ");
    await refresh(ctx, body, st);
  }));

  // Bối cảnh
  const addLoc = $("#add-loc");
  if (addLoc) addLoc.addEventListener("click", () => addLocationDialog(ctx, st, () => refresh(ctx, body, st)));
  body.querySelectorAll("[data-lset]").forEach((btn) => btn.addEventListener("click", async () => {
    const picked = await ctx.api.pick_images(false);
    if (!picked || picked.error) { if (picked && picked.error) ctx.toast(picked.error.message); return; }
    const imgs = picked.images || [];
    if (!imgs.length) return;
    const r = await ctx.api.set_char_location(st.cid, btn.dataset.lset, null, imgs[0].token);
    if (r && r.error) { ctx.toast(r.error.message); return; }
    clearImageCache();
    ctx.toast("Đã cập nhật ảnh bối cảnh");
    await refresh(ctx, body, st);
  }));

  // Sửa thông tin nhân vật
  const editBtn = $("#ch-edit-btn");
  if (editBtn) editBtn.addEventListener("click", () => { st.editingInfo = !st.editingInfo; draw(ctx, body, st); });
  const ec = $("#ch-e-cancel");
  if (ec) ec.addEventListener("click", () => { st.editingInfo = false; draw(ctx, body, st); });
  const es = $("#ch-e-save");
  if (es) es.addEventListener("click", async () => {
    const patch = {
      name: $("#ch-e-name").value,
      gender: $("#ch-e-gender").value,
      look: $("#ch-e-look").value,
      keep: $("#ch-e-keep").value,
      note: $("#ch-e-note").value,
    };
    const r = await ctx.api.update_char(st.cid, patch);
    if (r && r.error) { $("#ch-e-msg").innerHTML = `<div class="alert" role="alert">${esc(r.error.message)}</div>`; return; }
    st.editingInfo = false;
    ctx.toast("Đã cập nhật thông tin nhân vật");
    await refresh(ctx, body, st);
  });

  if (st.tab !== "voice" || !hasLockedVoice(st.cv)) return;
  $("#lk-play").addEventListener("click", () => play(ctx, "char", null, st.cid));
  body.querySelectorAll('input[name="pick"]').forEach((r) => r.addEventListener("change", () => { st.cur.pick = r.value; draw(ctx, body, st); }));
  const spd = $("#spd");
  spd.addEventListener("input", () => { st.cur.speed = Math.round(Number(spd.value) * 100) / 100; $("#spd-o").textContent = speedText(st.cur.speed); });
  spd.addEventListener("change", () => draw(ctx, body, st));
  $("#spd-play").addEventListener("click", async () => {
    if (!st.trial) return;
    const r = await ctx.api.voice_tempo(st.trial.rel, st.cur.speed);
    if (!r || r.error) { ctx.toast(r && r.error ? r.error.message : "Không đổi được tốc độ"); return; }
    play(ctx, "trial", r.rel);
  });
  const mb = moodBlock(st.cv, st.moodTrial);
  body.querySelectorAll("[data-mood]").forEach((b) => b.addEventListener("click", () => {
    const row = mb.rows.find((r) => r.key === b.dataset.mood);
    if (row && row.rel) play(ctx, row.kind, row.rel, st.cid);
  }));
  const mk = $("#mk");
  if (mk) mk.addEventListener("click", () => moods(ctx, body, st));
  $("#sv").addEventListener("click", async () => {
    const msg = $("#sv-msg");
    const show = (t) => { msg.innerHTML = t ? `<div class="alert" role="alert">${esc(t)}</div>` : ""; };
    show("");
    const emo = st.cur.pick === "emotion";
    if (emo && mb.state !== "ready" && mb.state !== "new") { show("Tạo câu mẫu cảm xúc trước"); return; }
    const r = await ctx.api.voice_save_style(st.cid, st.cur.pick, st.cur.speed, emo && mb.state === "new" ? st.moodTrial.dir : null);
    if (r && r.error) { show(r.error.message); return; }
    ctx.toast("Đã lưu kiểu và tốc độ");
    st.moodTrial = null;
    await refresh(ctx, body, st);
  });
  $("#rv").addEventListener("click", async () => {
    const ok = await ask(ctx, { title: "Quay lại giọng trước?", lines: ["Giọng hiện tại được giữ trong lịch sử."], ok: "Quay lại" });
    if (!ok) return;
    st.moodTrial = null;
    const r = await ctx.api.voice_revert(st.cid);
    ctx.toast(r && r.error ? r.error.message : "Đã quay lại giọng trước");
    await refresh(ctx, body, st);
  });
}

/** Kết quả Đọc thử giữ ở st.msg (chuỗi đã esc) để màn vẽ lại vẫn còn; dòng tiến độ nằm ở #vc-job ngoài phần vẽ lại. */
function showMsg(body, st, html) {
  st.msg = html;
  const m = body.querySelector("#trial-msg");
  if (m) m.innerHTML = html;
  wireMsg(body, st);
}

function wireMsg(body, st) {
  const b = body.querySelector("#tr-again");
  if (b && st.trial) b.addEventListener("click", () => play(st.ctx, "trial", st.trial.rel));
}

function setTrialButtons(body, st) {
  body.querySelectorAll('[data-k="trial"],[data-k="lock"],#mk').forEach((b) => { b.disabled = st.busy; });
  const sp = body.querySelector("#spd-play");
  if (sp && st.trial) { sp.disabled = false; sp.removeAttribute("title"); }
}

async function trial(ctx, body, st, name, free = false) {
  if (st.busy) return;
  st.ctx = ctx;
  showMsg(body, st, "");
  st.busy = true;
  setTrialButtons(body, st);
  const r = await ctx.api.voice_trial(st.cid, name, st.line, st.cur ? st.cur.pick : null, st.cur ? st.cur.speed : null, free);
  if (!r || r.error || r.need_free) { st.busy = false; setTrialButtons(body, st); }
  if (r && r.need_free) {
    const ok = await ask(ctx, { title: "Dỡ model ComfyUI rồi đọc thử?", lines: ["ComfyUI đang giữ bộ nhớ card màn hình; đọc thử cần chỗ trống. Lần render sau ComfyUI tự nạp lại."], ok: "Dỡ và đọc thử" });
    if (!ok) return;
    return trial(ctx, body, st, name, true);
  }
  if (!r || r.error) { showMsg(body, st, `<div class="alert" role="alert">${esc(r && r.error ? r.error.message : "Không đọc thử được")}</div>`); return; }
  const cid = st.cid;
  const res = await poll(ctx.api, r.job, { host: st.jobHost, label: `Đang đọc thử ${name}` });
  st.busy = false;
  setTrialButtons(body, st);
  if (st.cid !== cid) return;
  if (res.state !== "done") {
    if (res.state !== "cancelled") showMsg(body, st, `<div class="alert" role="alert">${esc(res.error ? res.error.message : "Đọc thử lỗi")} · xem nhật ký ở logs/app.log</div>`);
    return;
  }
  st.trial = res.result;
  setTrialButtons(body, st);
  showMsg(body, st, `<p class="muted" role="status">Đọc thử ${esc(name)}: ${res.result.seconds == null ? "?" : esc(fmtNum(res.result.seconds, 1))} s, Whisper nghe “${esc(res.result.heard || "")}”. <button type="button" class="btn-ghost btn-sm" id="tr-again">▶ Nghe lại</button></p>`);
  play(ctx, "trial", st.trial.rel);
}

async function moods(ctx, body, st, free = false) {
  if (st.busy) return;
  st.ctx = ctx;
  st.moodErr = "";
  const err = (t) => { st.moodErr = `<div class="alert" role="alert">${esc(t)}</div>`; const m = body.querySelector("#mood-err"); if (m) m.innerHTML = st.moodErr; };
  const m0 = body.querySelector("#mood-err");
  if (m0) m0.innerHTML = "";
  st.busy = true;
  setTrialButtons(body, st);
  const r = await ctx.api.voice_moods(st.cid, free);
  if (!r || r.error || r.need_free) { st.busy = false; setTrialButtons(body, st); }
  if (r && r.need_free) {
    const ok = await ask(ctx, { title: "Dỡ model ComfyUI rồi tạo câu mẫu?", lines: ["ComfyUI đang giữ bộ nhớ card màn hình; tạo câu mẫu cần chỗ trống. Lần render sau ComfyUI tự nạp lại."], ok: "Dỡ và tạo" });
    if (!ok) return;
    return moods(ctx, body, st, true);
  }
  if (!r || r.error) { err(r && r.error ? r.error.message : "Không tạo được câu mẫu"); return; }
  const cid = st.cid, ref = st.cv ? st.cv.ref_wav : "";
  const res = await poll(ctx.api, r.job, { host: st.jobHost, label: "Đang tạo câu mẫu cảm xúc" });
  st.busy = false;
  if (st.cid !== cid) { setTrialButtons(body, st); return; }
  if (res.state !== "done") {
    if (res.state !== "cancelled") st.moodErr = `<div class="alert" role="alert">${esc(res.error ? res.error.message : "Tạo câu mẫu lỗi")} · xem nhật ký ở logs/app.log</div>`;
    draw(ctx, body, st);
    return;
  }
  st.moodTrial = { ...res.result, ref };
  draw(ctx, body, st);
}

function previewImageDialog(ctx, rel, title) {
  const ov = ctx.dialog(`<div role="dialog" aria-labelledby="pv-h" class="card col" style="max-width:720px;width:calc(100% - 48px);max-height:calc(100vh - 48px);overflow:auto">
    <div class="row" style="align-items:center"><h2 id="pv-h" class="grow">${esc(title || "Xem ảnh")}</h2><button type="button" class="btn-ghost btn-sm" id="pv-close">Đóng</button></div>
    <div id="pv-box" style="display:grid;place-items:center;min-height:240px;background:var(--surf2);border-radius:12px;overflow:hidden"><span class="muted">Đang tải ảnh…</span></div>
  </div>`);
  ov.querySelector("#pv-close").addEventListener("click", () => ctx.closeDialog());
  loadImage(ctx.api, rel, "data").then((im) => {
    const box = ov.querySelector("#pv-box");
    if (!box || !box.isConnected) return;
    if (!im || im.error || !im.data_url) { box.innerHTML = `<span class="alert">Không mở được ảnh</span>`; return; }
    box.innerHTML = "";
    const img = document.createElement("img");
    img.src = im.data_url;
    img.alt = title || "";
    img.style.cssText = "max-width:100%;max-height:74vh;object-fit:contain;display:block";
    box.append(img);
  });
}

function addCharDialog(ctx, st, done) {
  const f = { faceToken: "", faceName: "", locToken: "", locName: "", idEdited: false };
  const existing = st.lib.chars.map((c) => c.id);
  const ov = ctx.dialog(`<div role="dialog" aria-labelledby="ac-h" class="card col" style="max-width:620px;width:calc(100% - 48px);max-height:calc(100vh - 48px);overflow:auto">
    <h2 id="ac-h">Thêm nhân vật</h2>
    <div class="row wrap" style="gap:12px">
      <div class="grow"><label class="lbl" for="ac-name">Tên nhân vật</label><input type="text" id="ac-name" maxlength="80" placeholder="vd Linh"></div>
      <div style="width:180px"><label class="lbl" for="ac-id">Mã thư mục</label><input type="text" id="ac-id" maxlength="40" placeholder="vd linh" spellcheck="false" autocomplete="off"></div>
    </div>
    <div><label class="lbl" for="ac-gender">Giới tính</label>
      <select id="ac-gender"><option value="female">Nữ (she/her)</option><option value="male">Nam (he/his)</option></select></div>
    <div><label class="lbl" for="ac-look">Mô tả ngoại hình (tiếng Anh ngắn cho prompt)</label>
      <textarea id="ac-look" rows="2" maxlength="600" placeholder="vd young Vietnamese woman, shoulder-length black hair, neat casual outfit"></textarea></div>
    <div><label class="lbl" for="ac-note">Ghi chú (tùy chọn)</label><input type="text" id="ac-note" maxlength="200"></div>
    <div class="col" style="gap:6px"><span class="lbl">Ảnh gương mặt chính diện (bắt buộc)</span>
      <div class="row wrap" style="gap:10px;align-items:center">
        <button type="button" class="btn-ghost" id="ac-face">Chọn ảnh gương mặt…</button>
        <span class="muted" id="ac-fname">Chưa chọn ảnh</span>
      </div>
      <div id="ac-fprev" style="width:96px;height:128px;border-radius:8px;background:var(--surf2);overflow:hidden;display:none"></div>
    </div>
    <details><summary class="lbl" style="cursor:pointer">Thêm ảnh bối cảnh đầu tiên (tùy chọn)</summary>
      <div class="col" style="gap:8px;margin-top:8px">
        <div class="row wrap" style="gap:12px">
          <div style="width:180px"><label class="lbl" for="ac-lid">Mã bối cảnh</label><input type="text" id="ac-lid" value="vanity" maxlength="40" spellcheck="false"></div>
          <div class="grow"><label class="lbl" for="ac-lprompt">Mô tả ngắn</label><input type="text" id="ac-lprompt" placeholder="clean bedroom vanity, soft daylight" maxlength="400"></div>
        </div>
        <div class="row wrap" style="gap:10px;align-items:center">
          <button type="button" class="btn-ghost btn-sm" id="ac-lbtn">Chọn ảnh bối cảnh…</button>
          <span class="muted" id="ac-lname">Chưa chọn ảnh</span>
        </div>
      </div>
    </details>
    <p class="err" id="ac-err" role="alert"></p>
    <div class="row" style="justify-content:flex-end;gap:8px">
      <button type="button" class="btn-ghost" id="ac-close">Hủy</button>
      <button type="button" class="btn" id="ac-save" disabled>Tạo nhân vật</button>
    </div>
  </div>`);
  const $ = (s) => ov.querySelector(s);
  const check = () => {
    const r = charCreateReady(
      { id: $("#ac-id").value.trim(), name: $("#ac-name").value, look: $("#ac-look").value, faceToken: f.faceToken },
      existing,
    );
    $("#ac-save").disabled = !r.ok;
    $("#ac-err").textContent = r.ok ? "" : r.error;
    return r;
  };
  $("#ac-name").addEventListener("input", () => {
    if (!f.idEdited) $("#ac-id").value = slugifyCharId($("#ac-name").value);
    check();
  });
  $("#ac-id").addEventListener("input", () => { f.idEdited = true; check(); });
  $("#ac-look").addEventListener("input", check);
  $("#ac-face").addEventListener("click", async () => {
    const p = await ctx.api.pick_images(false);
    if (!p || p.error) { if (p && p.error) $("#ac-err").textContent = p.error.message; return; }
    const imgs = p.images || [];
    if (!imgs.length) return;
    f.faceToken = imgs[0].token;
    f.faceName = imgs[0].name;
    $("#ac-fname").textContent = f.faceName;
    const stg = await ctx.api.stage_picked(f.faceToken);
    if (stg && !stg.error && stg.image) {
      const im = await loadImage(ctx.api, stg.image, "tmp");
      if (im && !im.error && im.data_url && $("#ac-fprev").isConnected) {
        const box = $("#ac-fprev");
        box.style.display = "block";
        box.innerHTML = `<img src="${im.data_url}" alt="" style="width:100%;height:100%;object-fit:cover;display:block">`;
      }
    }
    check();
  });
  $("#ac-lbtn").addEventListener("click", async () => {
    const p = await ctx.api.pick_images(false);
    if (!p || p.error) return;
    const imgs = p.images || [];
    if (!imgs.length) return;
    f.locToken = imgs[0].token;
    f.locName = imgs[0].name;
    $("#ac-lname").textContent = f.locName;
  });
  $("#ac-close").addEventListener("click", () => ctx.closeDialog());
  $("#ac-save").addEventListener("click", async () => {
    if (!check().ok) return;
    $("#ac-save").disabled = true;
    const cid = $("#ac-id").value.trim();
    const data = {
      name: $("#ac-name").value.trim(),
      gender: $("#ac-gender").value,
      look: $("#ac-look").value.trim(),
      note: $("#ac-note").value.trim(),
    };
    const locId = f.locToken ? ($("#ac-lid").value.trim() || "vanity") : null;
    const locData = f.locToken && $("#ac-lprompt").value.trim() ? { prompt: $("#ac-lprompt").value.trim() } : null;
    const r = await ctx.api.create_char(cid, data, f.faceToken, locId, locData, f.locToken || null);
    if (!r || r.error) {
      $("#ac-err").textContent = r && r.error ? r.error.message : "Không tạo được nhân vật";
      $("#ac-save").disabled = false;
      return;
    }
    clearImageCache();
    st.cid = ctx.voiceChar = r.id;
    ctx.closeDialog();
    ctx.toast(`Đã tạo nhân vật ${r.name}`);
    await done();
  });
}

function addLocationDialog(ctx, st, done) {
  const f = { token: "", name: "" };
  const ov = ctx.dialog(`<div role="dialog" aria-labelledby="al-h" class="card col" style="max-width:520px;width:calc(100% - 48px)">
    <h2 id="al-h">Thêm bối cảnh</h2>
    <div><label class="lbl" for="al-id">Mã bối cảnh</label><input type="text" id="al-id" placeholder="vd living_room" maxlength="40" spellcheck="false"></div>
    <div><label class="lbl" for="al-prompt">Mô tả bối cảnh (prompt tiếng Anh)</label><input type="text" id="al-prompt" placeholder="bright living room sofa, natural daylight" maxlength="400"></div>
    <div class="row wrap" style="gap:10px;align-items:center"><button type="button" class="btn-ghost" id="al-pick">Chọn ảnh bối cảnh…</button><span class="muted" id="al-fname">Chưa chọn ảnh</span></div>
    <p class="err" id="al-err" role="alert"></p>
    <div class="row" style="justify-content:flex-end;gap:8px"><button type="button" class="btn-ghost" id="al-close">Hủy</button><button type="button" class="btn" id="al-save" disabled>Lưu bối cảnh</button></div>
  </div>`);
  const $ = (s) => ov.querySelector(s);
  const check = () => {
    const idOk = /^[a-z0-9]+(?:[-_][a-z0-9]+)*$/.test($("#al-id").value.trim());
    $("#al-save").disabled = !(idOk && f.token);
  };
  $("#al-id").addEventListener("input", check);
  $("#al-pick").addEventListener("click", async () => {
    const p = await ctx.api.pick_images(false);
    if (!p || p.error) return;
    const imgs = p.images || [];
    if (!imgs.length) return;
    f.token = imgs[0].token;
    f.name = imgs[0].name;
    $("#al-fname").textContent = f.name;
    check();
  });
  $("#al-close").addEventListener("click", () => ctx.closeDialog());
  $("#al-save").addEventListener("click", async () => {
    $("#al-save").disabled = true;
    const r = await ctx.api.set_char_location(st.cid, $("#al-id").value.trim(), { prompt: $("#al-prompt").value.trim() }, f.token);
    if (!r || r.error) { $("#al-err").textContent = r && r.error ? r.error.message : "Không lưu được bối cảnh"; $("#al-save").disabled = false; return; }
    clearImageCache();
    ctx.closeDialog();
    ctx.toast("Đã lưu bối cảnh");
    await done();
  });
}

function addDialog(ctx, st, done) {
  const f = { src: "import", file: null, fileName: "", kind: null, fileToken: null, consentName: "", note: "" };
  const ov = ctx.dialog(`<div role="dialog" aria-labelledby="ad-h" class="card col" style="max-width:640px;width:calc(100% - 48px);max-height:calc(100vh - 48px);overflow:auto">
    <h2 id="ad-h">Thêm giọng mẫu</h2>
    <div class="seg" role="radiogroup" aria-label="Nguồn"><label><input type="radio" name="src" value="import" checked>Nhập file</label><label><input type="radio" name="src" value="record">Thu mic</label></div>
    <div id="ad-import" class="col" style="gap:8px">
      <div class="row" style="gap:8px;align-items:center"><button type="button" class="btn-ghost" id="ad-file">Chọn file…</button><span class="muted" id="ad-fname">Chưa chọn file</span></div>
      <div class="row" style="gap:12px"><div><label class="lbl" for="ad-a">Từ giây</label><input type="number" id="ad-a" min="0" step="0.1" style="width:120px"></div>
        <div><label class="lbl" for="ad-b">Đến giây</label><input type="number" id="ad-b" min="0" step="0.1" style="width:120px"></div></div>
      <p class="faint">Để trống thì Whisper tự chọn đoạn 5–12 s.</p></div>
    <div id="ad-record" class="col" style="gap:8px" hidden>
      <label class="lbl" for="ad-dev">Mic</label><select id="ad-dev"><option value="">Mic đầu tiên</option></select>
      <p class="faint">Bấm Lưu là bắt đầu thu 15 s ngay. Đọc to, tự nhiên như đang quay video.</p></div>
    <div><label class="lbl" for="ad-name">Tên giọng</label><input type="text" id="ad-name" placeholder="vd lan-hn" spellcheck="false" autocomplete="off"></div>
    <fieldset style="border:0;padding:0;margin:0" class="col"><legend class="lbl">Căn cứ đồng ý (bắt buộc)</legend>
      <label><input type="radio" name="cs" value="self">Giọng của tôi</label>
      <label><input type="radio" name="cs" value="file">Có bản đồng ý của người được thu</label>
      <div class="row" style="gap:8px;align-items:center;padding-left:24px"><button type="button" class="btn-ghost btn-sm" id="ad-cfile">Chọn file đồng ý…</button><span class="muted" id="ad-cname"></span></div>
      <label><input type="radio" name="cs" value="synthetic">Giọng AI tạo (ghi nguồn)</label>
      <label><input type="radio" name="cs" value="licensed">Giọng mua có giấy phép (ghi chú)</label>
      <input type="text" id="ad-note" placeholder="Nguồn hoặc ghi chú giấy phép" style="margin-left:24px;max-width:360px">
      <p class="err" id="ad-cerr" role="alert"></p></fieldset>
    <div id="ad-host"></div><div id="ad-out"></div>
    <div class="row" style="justify-content:flex-end;gap:8px"><button type="button" class="btn-ghost" id="ad-close">Hủy</button><button type="button" class="btn" id="ad-save" disabled>Lưu vào thư viện</button></div>
  </div>`);
  const $ = (s) => ov.querySelector(s);
  const names = st.lib.voices.map((v) => v.name);
  const check = () => {
    const c = consentFrom({ kind: f.kind, fileToken: f.fileToken, note: $("#ad-note").value });
    const ne = nameError($("#ad-name").value.trim(), names);
    $("#ad-cerr").textContent = f.kind ? (c.error || "") : "";
    $("#ad-save").disabled = !!(c.error || ne || (f.src === "import" && !f.file));
    return c;
  };
  ov.querySelectorAll('input[name="src"]').forEach((r) => r.addEventListener("change", async () => {
    f.src = r.value;
    $("#ad-import").hidden = f.src !== "import";
    $("#ad-record").hidden = f.src !== "record";
    if (f.src === "record" && $("#ad-dev").options.length === 1) {
      const d = await ctx.api.voice_devices();
      ((d && d.devices) || []).forEach((n) => { const o = document.createElement("option"); o.value = o.textContent = n; $("#ad-dev").appendChild(o); });
    }
    check();
  }));
  $("#ad-file").addEventListener("click", async () => {
    const r = await ctx.api.pick_audio_file();
    if (r && r.token) { f.file = r.token; $("#ad-fname").textContent = r.name; }
    check();
  });
  $("#ad-cfile").addEventListener("click", async () => {
    const r = await ctx.api.pick_consent_file();
    if (r && r.token) { f.fileToken = r.token; $("#ad-cname").textContent = r.name; f.kind = "file"; $('input[name="cs"][value="file"]').checked = true; }
    check();
  });
  ov.querySelectorAll('input[name="cs"]').forEach((r) => r.addEventListener("change", () => { f.kind = r.value; check(); }));
  $("#ad-note").addEventListener("input", check);
  $("#ad-name").addEventListener("input", check);
  $("#ad-close").addEventListener("click", () => { ctx.closeDialog(); done(); });
  $("#ad-save").addEventListener("click", async () => {
    const c = check();
    if (c.error) return;
    const num = (s) => ($(s).value === "" ? null : Number($(s).value));
    const name = $("#ad-name").value.trim();
    $("#ad-save").disabled = true;
    const r = await ctx.api.voice_add(f.src, name, c.value, f.file, f.fileToken, num("#ad-a"), num("#ad-b"), $("#ad-dev").value || null);
    if (!r || r.error) { $("#ad-out").innerHTML = `<div class="alert" role="alert">${esc(r && r.error ? r.error.message : "Không thêm được")}</div>`; check(); return; }
    const res = await poll(ctx.api, r.job, { host: $("#ad-host"), label: f.src === "record" ? "Đang thu 15 s rồi chép lời" : "Đang xử lý giọng mẫu" });
    if (res.state !== "done") { $("#ad-out").innerHTML = res.state === "cancelled" ? "" : `<div class="alert" role="alert">${esc(res.error ? res.error.message : "Lỗi")}</div>`; check(); return; }
    const v = res.result.voice;
    $("#ad-save").hidden = true;
    $("#ad-close").textContent = "Xong";
    $("#ad-out").innerHTML = `<div class="col" style="gap:6px"><p role="status">Đã lưu ${esc(v.name)} (${esc(voiceMeta(v))}). Chưa gán cho nhân vật nào.</p>
      ${v.warnings.map((w) => `<p class="chip warn">Cảnh báo: ${esc(w)}</p>`).join("")}
      <label class="lbl" for="ad-text">Lời Whisper chép (sửa nếu sai)</label><textarea id="ad-text" rows="2">${esc(v.ref_text)}</textarea>
      <div class="row" style="gap:8px"><button type="button" class="btn-ghost btn-sm" id="ad-play">▶ Nghe</button><button type="button" class="btn-sm" id="ad-tsave">Lưu lời</button></div></div>`;
    $("#ad-play").addEventListener("click", () => play(ctx, "voice", v.name));
    $("#ad-tsave").addEventListener("click", async () => {
      const t = await ctx.api.voice_set_text(v.name, $("#ad-text").value);
      ctx.toast(t && t.error ? t.error.message : "Đã lưu lời");
    });
  });
}
