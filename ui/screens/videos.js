import { esc } from "../esc.js";
import { ico } from "../icons.js";
import { loadImage } from "../lib/img.js";
import { videoChips } from "../lib/renderfmt.js";
import { listChip } from "../lib/policyfmt.js";
import { filterVideos } from "../lib/uxfmt.js";
import { newS3 } from "./step3a.js";

export async function render(ctx, el) {
  const r = await ctx.api.list_videos();
  if (!el.isConnected) return;
  const vids = (r && r.videos) || [];
  const infos = await Promise.all(vids.map((v) => ctx.api.video_info(v.id).catch(() => null)));
  if (!el.isConnected) return;

  el.innerHTML = `<div class="page">
    <style>
      .vrow{display:flex;align-items:center;gap:14px;flex-wrap:wrap;width:100%;text-align:left;background:none;border:0;border-top:1px solid var(--line);padding:12px 14px;min-height:56px;font:inherit;color:inherit;cursor:pointer}
      .vrow:first-child{border-top:0}
      .vrow:hover{background:var(--surf2)}
      .vrow:focus-visible{outline:2px solid var(--ink);outline-offset:-2px}
      .vrow .slot.tall{overflow:hidden;flex:0 0 auto}
      .vrow .slot.tall img{width:100%;height:100%;object-fit:cover;display:block}
    </style>
    <div class="row wrap"><h1 class="grow">Video</h1><button type="button" class="btn" id="new-vid">${ico("plus")} Video mới</button></div>
    ${r && r.error ? `<div class="alert" role="alert">${esc(r.error.message)}</div>` : ""}
    <div class="row wrap" style="gap:12px">
      <div style="flex:1;min-width:220px"><label class="lbl" for="vq">Tìm kiếm</label><input type="search" id="vq" placeholder="Mã video, sản phẩm, nhân vật"></div>
      <div style="width:260px"><label class="lbl" for="flt">Lọc theo trạng thái</label>
        <select id="flt">
          <option value="">Tất cả (${vids.length})</option>
          <option value="wip">Đang dở</option>
          <option value="done">Đã xong</option>
          <option value="policy_fail">Cần kiểm / chưa đạt Policy</option>
          <option value="policy_pass">Policy đạt</option>
        </select></div>
    </div>
    <div id="list"></div></div>`;

  const list = el.querySelector("#list");
  const startNew = () => { ctx.resetWizard(); ctx.go("#products"); };
  el.querySelector("#new-vid").addEventListener("click", () => { ctx.resetWizard(); ctx.go("#new/1"); });

  const openStoryboard = async (vid, shots, product, platforms = ["tiktok"]) => {
    const pid = product || (shots && shots.product) || null;
    const char = (shots && shots.char) || null;
    const location = (shots && shots.location) || null;
    const angle = { title: "(video có sẵn)", hook: "", outline: [] };
    let v = { blocking: [], keyframe: [], warn: [], facts: [] };
    try {
      const vr = await ctx.api.validate(shots, pid, platforms);
      if (vr && !vr.error) v = vr;
    } catch (_) {}
    ctx.resetWizard({
      product: pid, step1Done: true, video: { id: vid, shots },
      s3: { ...newS3(pid), char, location }, angle,
      sb: {
        key: `${pid}|${char}|${location}`, shots, vid, savedVid: null,
        sel: 0, angleSig: JSON.stringify([angle.title, angle.hook, angle.outline]),
        issues: v, warning: "", fromVideo: true, char, location, platforms,
      },
    });
    ctx.go("#new/3b");
  };

  const openVideo = async (vid, targetStep = null) => {
    const info = await ctx.api.video_info(vid);
    if (!info || info.error) { ctx.toast("Không mở được video này."); return; }
    if (targetStep === "#new/3b") {
      await openStoryboard(info.vid, info.shots, info.product, info.platforms || ["tiktok"]);
      return;
    }
    ctx.state.video = { id: info.vid, shots: info.shots };
    ctx.state.product = info.product || null;
    ctx.state.kf = null;
    ctx.state.render = null;
    if (targetStep) { ctx.go(targetStep); return; }
    ctx.go(info.mp4 || info.interrupted ? "#new/5" : "#new/4");
  };

  const draw = () => {
    if (!vids.length) {
      list.innerHTML = `<div class="drop"><p class="muted">Chưa có video nào.</p><button type="button" class="btn" id="new2">${ico("plus")} Video mới</button></div>`;
      list.querySelector("#new2").addEventListener("click", startNew);
      return;
    }
    const status = el.querySelector("#flt").value;
    const query = el.querySelector("#vq").value;
    const shown = filterVideos(vids, infos, { status, query });
    if (!shown.length) {
      list.innerHTML = `<p class="muted" role="status">Không có video khớp bộ lọc.</p>`;
      return;
    }
    list.innerHTML = `<div class="card flat" style="padding:0;overflow:hidden">${shown.map(({ v, info }) => {
      const pc = listChip(info && info.policy !== undefined ? info.policy : v.policy);
      const patChip = v.pattern_id ? [{ cls: "", text: `Công thức: ${v.pattern_id}` }] : [];
      const chips = [...videoChips(info), ...(pc ? [pc] : []), ...patChip].map((c) => `<span class="chip ${c.cls}">${esc(c.text)}</span>`).join("");
      return `<div class="vrow" role="button" tabindex="0" data-vid="${esc(v.id)}">
        <span class="slot tall" ${v.thumb ? `data-vthumb="${esc(v.thumb)}"` : ""} aria-hidden="true">9:16</span>
        <span style="flex:1 1 220px;min-width:0;display:block">
          <strong>${esc(v.id)}</strong>
          <span class="faint" style="display:block">${esc(v.char || "")}${v.location ? " · " + esc(v.location) : ""}</span>
          <span style="display:block;overflow-wrap:anywhere">${esc(v.product || "")}</span>
        </span>
        <span class="row wrap" style="gap:6px">${chips}</span>
        <span class="row wrap" style="gap:6px">
          <button type="button" class="btn-ghost btn-sm" data-clone="${esc(v.id)}">Biến thể Hook</button>
          <button type="button" class="btn-ghost btn-sm" data-extract="${esc(v.id)}">Lưu công thức</button>
          <button type="button" class="btn-ghost btn-sm" data-sb="${esc(v.id)}">Kịch bản</button>
          <button type="button" class="btn-ghost btn-sm" data-dir="${esc(v.id)}" title="Mở thư mục video">Thư mục</button>
        </span></div>`;
    }).join("")}</div>`;

    list.querySelectorAll("[data-vthumb]").forEach((slot) => {
      loadImage(ctx.api, slot.dataset.vthumb, "data").then((im) => {
        if (!slot.isConnected || !im || !im.data_url) return;
        slot.textContent = "";
        const img = document.createElement("img");
        img.src = im.data_url;
        img.alt = "";
        slot.append(img);
      });
    });
  };

  el.querySelector("#flt").addEventListener("change", draw);
  el.querySelector("#vq").addEventListener("input", draw);
  draw();

  async function openCloneModal(vid) {
    const [info, lp] = await Promise.all([
      ctx.api.video_info(vid),
      ctx.api.list_patterns ? ctx.api.list_patterns() : Promise.resolve({ patterns: [] }),
    ]);
    if (!info || info.error || !info.shots) { ctx.toast("Không đọc được kịch bản video này."); return; }
    const s1 = (info.shots.shots || [])[0] || {};
    const curHook = s1.line || s1.vo || "";
    const pats = (lp && lp.patterns) || [];
    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="cln-h" class="card col" style="max-width:540px;width:calc(100% - 32px)">
      <h2 id="cln-h">Tạo biến thể Hook (${esc(vid)})</h2>
      <p class="faint">Nhân bản sang mã mới (<span class="mono">${esc(vid)}-v2…</span>), giữ nguyên nhân vật, bối cảnh và keyframe đã ghép.</p>
      <div id="cln-err" class="alert" role="alert" hidden></div>
      <div><label class="lbl" for="cln-hook">Câu Hook mới cho cảnh 1</label><textarea id="cln-hook" rows="3">${esc(curHook)}</textarea></div>
      <div><label class="lbl" for="cln-pat">Gắn công thức kịch bản (tùy chọn)</label>
        <select id="cln-pat">
          <option value="">Giữ nguyên</option>
          ${pats.map((p) => `<option value="${esc(p.id)}"${info.shots.pattern_id === p.id ? " selected" : ""}>${esc(p.name)}</option>`).join("")}
        </select></div>
      <div class="row" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn-ghost" id="cln-no">Hủy</button>
        <button type="button" class="btn" id="cln-ok">Tạo &amp; mở kịch bản</button>
      </div>
    </div>`);
    ov.querySelector("#cln-no").onclick = () => ctx.closeDialog();
    ov.querySelector("#cln-ok").onclick = async () => {
      const btn = ov.querySelector("#cln-ok"), err = ov.querySelector("#cln-err");
      btn.disabled = true; err.hidden = true;
      try {
        const res = await ctx.api.clone_video_hook(vid, ov.querySelector("#cln-hook").value, ov.querySelector("#cln-pat").value || null);
        if (res && res.error) { err.textContent = res.error.message; err.hidden = false; return; }
        ctx.closeDialog();
        ctx.toast(`Đã tạo biến thể ${res.vid}.`);
        await openStoryboard(res.vid, res.shots, res.shots.product || info.product, info.platforms || ["tiktok"]);
      } finally { btn.disabled = false; }
    };
  }

  async function openExtractModal(vid) {
    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="vex-h" class="card col" style="max-width:480px;width:calc(100% - 32px)">
      <h2 id="vex-h">Lưu công thức từ ${esc(vid)}</h2>
      <p class="faint">Rút cấu trúc nhịp beat để tái sử dụng cho các sản phẩm khác trong Kho Kịch Bản.</p>
      <div id="vex-err" class="alert" role="alert" hidden></div>
      <div><label class="lbl" for="vex-pid">Mã công thức (slug)</label><input id="vex-pid" type="text" placeholder="vd: cong-thuc-${esc(vid).slice(0, 24)}"></div>
      <div><label class="lbl" for="vex-name">Tên công thức</label><input id="vex-name" type="text" placeholder="vd: Review 1-Shot chuẩn (${esc(vid)})"></div>
      <div class="row" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn-ghost" id="vex-no">Hủy</button>
        <button type="button" class="btn" id="vex-ok">Lưu vào Kho</button>
      </div>
    </div>`);
    ov.querySelector("#vex-no").onclick = () => ctx.closeDialog();
    ov.querySelector("#vex-ok").onclick = async () => {
      const btn = ov.querySelector("#vex-ok"), err = ov.querySelector("#vex-err");
      btn.disabled = true; err.hidden = true;
      try {
        const res = await ctx.api.extract_pattern_from_video(
          vid, ov.querySelector("#vex-pid").value.trim(),
          ov.querySelector("#vex-name").value.trim() || `Công thức từ ${vid}`, ["tiktok", "shopee"], "custom"
        );
        if (res && res.error) { err.textContent = res.error.message; err.hidden = false; return; }
        ctx.closeDialog();
        ctx.toast(`Đã lưu công thức "${res.pattern.name}".`);
      } finally { btn.disabled = false; }
    };
  }

  list.addEventListener("click", async (e) => {
    const cloneBtn = e.target.closest("[data-clone]");
    if (cloneBtn) { e.stopPropagation(); await openCloneModal(cloneBtn.dataset.clone); return; }
    const extBtn = e.target.closest("[data-extract]");
    if (extBtn) { e.stopPropagation(); await openExtractModal(extBtn.dataset.extract); return; }
    const sbBtn = e.target.closest("[data-sb]");
    if (sbBtn) { e.stopPropagation(); await openVideo(sbBtn.dataset.sb, "#new/3b"); return; }
    const dirBtn = e.target.closest("[data-dir]");
    if (dirBtn) { e.stopPropagation(); ctx.api.open_folder(dirBtn.dataset.dir); return; }
    const row = e.target.closest("[data-vid]");
    if (!row) return;
    await openVideo(row.dataset.vid);
  });
  list.addEventListener("keydown", async (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const row = e.target.closest("[data-vid]");
    if (!row || e.target !== row) return;
    e.preventDefault();
    await openVideo(row.dataset.vid);
  });
}
