import { esc } from "../esc.js";
import { poll } from "../poll.js";
import { fmtNum } from "../format.js";
import { ask } from "../lib/dialog.js";
import { speedText, voiceMeta, consentFrom, nameError, lockLine, dirty, trialHint, moodBlock } from "../lib/voicefmt.js";

/** Màn Nhân vật & Giọng (đợt 6a). Chỉ Khóa, Lưu kiểu/tốc độ, Quay lại giọng trước mới ghi char.json. */
const CSS = `<style>
  .vc-grid{display:grid;grid-template-columns:220px 1fr;gap:20px;align-items:start}
  .vc-char{display:block;width:100%;text-align:left;background:none;border:0;border-radius:12px;padding:10px 12px;min-height:44px;font:inherit;color:inherit;cursor:pointer}
  .vc-char[aria-current="true"]{background:var(--surf2);font-weight:700}
  .vc-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap;border-top:1px solid var(--line);padding:12px 0;min-height:56px}
  .vc-row:first-child{border-top:0}
  .vc-name{font-weight:700}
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
  el.innerHTML = `<div class="page">${CSS}<h1>Nhân vật &amp; Giọng</h1><div id="vc-body"></div><div id="vc-job"></div></div>`;
  const body = el.querySelector("#vc-body");
  if (!lib || lib.error) { body.innerHTML = `<div class="alert" role="alert">${esc(lib && lib.error ? lib.error.message : "Không đọc được thư viện giọng")}</div>`; return; }
  if (!lib.chars.length) { body.innerHTML = `<p class="muted">Chưa có nhân vật nào trong thư mục chars/.</p>`; return; }
  const st = { lib, cid: ctx.voiceChar && lib.chars.some((c) => c.id === ctx.voiceChar) ? ctx.voiceChar : lib.chars[0].id,
    cv: null, cur: null, trial: null, moodTrial: null, moodErr: "", line: "", busy: false, msg: "", jobHost: el.querySelector("#vc-job") };
  await loadChar(ctx, st);
  draw(ctx, body, st);
}

async function loadChar(ctx, st) {
  const r = await ctx.api.voice_char(st.cid);
  st.cv = r && !r.error ? r : null;
  st.cur = st.cv ? { pick: st.cv.pick, speed: st.cv.speed } : null;
  st.line = st.cv ? st.cv.default_line : "";
  st.trial = null;
  st.moodTrial = null;
  st.moodErr = "";
  st.msg = "";
}

async function refresh(ctx, body, st) {
  const lib = await ctx.api.voice_library();
  if (lib && !lib.error) st.lib = lib;
  const keep = { line: st.line, trial: st.trial, moodTrial: st.moodTrial, msg: st.msg, cur: st.cur };
  await loadChar(ctx, st);
  if (st.cv && keep.cur) st.cur = keep.cur;   // giữ kiểu/tốc độ đang chỉnh chưa lưu (vd sau khi đóng hộp thoại thêm mẫu)
  st.line = keep.line || st.line;
  st.moodTrial = keep.moodTrial;   // moodBlock tự bỏ bản làm cho giọng khác (ref không khớp)
  st.trial = keep.trial;   // cùng nhân vật: giữ bản Đọc thử để còn nghe ở tốc độ khác
  st.msg = keep.msg;
  draw(ctx, body, st);
}

function draw(ctx, body, st) {
  const ch = st.lib.chars.find((c) => c.id === st.cid) || st.lib.chars[0];
  const cv = st.cv;
  const lockedName = cv ? cv.name : null;
  const mb = moodBlock(cv, st.moodTrial);
  const isDirty = cv && (dirty(cv, st.cur) || (st.cur.pick === "emotion" && mb.state === "new"));
  const hint = trialHint(st.lib.trial_hint_s || 170);
  const dis = st.busy ? " disabled" : "";   // đang đọc thử / tạo câu mẫu: vẽ lại không được bật nút lại
  const rows = st.lib.voices.map((v) => {
    const mine = v.name === lockedName;
    return `<div class="vc-row" data-v="${esc(v.name)}">
      <button type="button" class="btn-ghost btn-sm" data-k="play" aria-label="Nghe câu mẫu ${esc(v.name)}">▶</button>
      <div class="grow col" style="gap:2px"><span class="vc-name">${esc(v.name)}</span><span class="faint">${esc(voiceMeta(v))}</span></div>
      ${mine ? `<span class="chip">${esc(ch.name)} đang dùng</span>` : `<button type="button" class="btn-ghost btn-sm" data-k="trial"${dis}>Đọc thử</button><button type="button" class="btn-sm" data-k="lock"${dis}>Khóa cho ${esc(ch.name)}</button>`}
    </div>`;
  }).join("");
  body.innerHTML = `<div class="vc-grid">
    <nav class="card col" aria-label="Nhân vật" style="padding:8px">
      ${st.lib.chars.map((c) => `<button type="button" class="vc-char" data-c="${esc(c.id)}" aria-current="${c.id === st.cid}">${esc(c.name)}</button>`).join("")}
      <p class="faint" style="padding:4px 12px">Nhân vật lấy từ thư mục chars/.</p>
    </nav>
    <div class="col" style="gap:20px">
      <section class="card col" aria-labelledby="lk-h"><h2 id="lk-h">Giọng đang khóa</h2>
        ${cv ? `<div class="row wrap" style="gap:12px;align-items:center">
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
          <div id="sv-msg"></div>`
          : `<div class="alert" role="alert">Không đọc được giọng của nhân vật này.</div>`}
      </section>
      <section class="card col" aria-labelledby="lb-h">
        <div class="row" style="align-items:center"><h2 id="lb-h" class="grow">Thư viện giọng</h2><button type="button" class="btn-ghost" id="add">+ Thêm giọng mẫu</button></div>
        ${rows ? `<div>${rows}</div>` : `<div class="drop"><p class="muted">Chưa có giọng mẫu nào.</p></div>`}
        <div class="col" style="gap:4px"><label class="lbl" for="line">Câu đọc thử</label><input type="text" id="line" maxlength="300" value="${esc(st.line)}"></div>
        <p class="faint">Đọc thử: ${esc(hint)}, có thể Hủy. Không ghi gì vào nhân vật cho tới khi bấm Khóa.</p>
        <div id="trial-msg">${st.msg}</div>
      </section>
    </div></div>`;
  wire(ctx, body, st, ch);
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
  body.querySelectorAll(".vc-char").forEach((b) => b.addEventListener("click", async () => {
    if (b.dataset.c === st.cid) return;
    st.cid = ctx.voiceChar = b.dataset.c;
    await loadChar(ctx, st);
    draw(ctx, body, st);
  }));
  $("#line").addEventListener("input", (e) => { st.line = e.target.value; });
  $("#add").addEventListener("click", () => addDialog(ctx, st, () => refresh(ctx, body, st)));
  body.querySelectorAll(".vc-row").forEach((row) => {
    const name = row.dataset.v;
    row.querySelector('[data-k="play"]').addEventListener("click", () => play(ctx, "voice", name));
    const t = row.querySelector('[data-k="trial"]');
    if (t) t.addEventListener("click", () => trial(ctx, body, st, name));
    const l = row.querySelector('[data-k="lock"]');
    if (l) l.addEventListener("click", async () => {
      const ok = await ask(ctx, { title: `Khóa giọng cho ${ch.name}?`, lines: [lockLine(st.cv && st.cv.name, name),
        "Giọng cũ vẫn giữ trong lịch sử, bấm Quay lại giọng trước để đổi lại."], ok: "Khóa" });
      if (!ok) return;
      st.moodTrial = null;
      const r = await ctx.api.voice_lock(st.cid, name);
      ctx.toast(r && r.error ? r.error.message : `Đã khóa ${name} cho ${ch.name}`);
      await refresh(ctx, body, st);
    });
  });
  if (!st.cv) return;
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
  st.busy = true;   // khóa nút ngay, trước khi API trả về (bấm liền 2 lần không gửi 2 lần)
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
  if (st.cid !== cid) return;   // đã sang nhân vật khác trong lúc chờ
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
  st.busy = true;   // khóa nút ngay, như Đọc thử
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
  if (st.cid !== cid) { setTrialButtons(body, st); return; }   // đã sang nhân vật khác trong lúc chờ
  if (res.state !== "done") {
    if (res.state !== "cancelled") st.moodErr = `<div class="alert" role="alert">${esc(res.error ? res.error.message : "Tạo câu mẫu lỗi")} · xem nhật ký ở logs/app.log</div>`;
    draw(ctx, body, st);
    return;
  }
  st.moodTrial = { ...res.result, ref };
  draw(ctx, body, st);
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
