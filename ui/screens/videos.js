import { esc } from "../esc.js";
import { ico } from "../icons.js";
import { loadImage } from "../lib/img.js";
import { videoChips } from "../lib/renderfmt.js";
import { listChip } from "../lib/policyfmt.js";
import { filterVideos } from "../lib/uxfmt.js";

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

  const openVideo = async (vid, targetStep = null) => {
    const info = await ctx.api.video_info(vid);
    if (!info || info.error) { ctx.toast("Không mở được video này."); return; }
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
      const chips = [...videoChips(info), ...(pc ? [pc] : [])].map((c) => `<span class="chip ${c.cls}">${esc(c.text)}</span>`).join("");
      return `<div class="vrow" role="button" tabindex="0" data-vid="${esc(v.id)}">
        <span class="slot tall" ${v.thumb ? `data-vthumb="${esc(v.thumb)}"` : ""} aria-hidden="true">9:16</span>
        <span style="flex:1 1 220px;min-width:0;display:block">
          <strong>${esc(v.id)}</strong>
          <span class="faint" style="display:block">${esc(v.char || "")}${v.location ? " · " + esc(v.location) : ""}</span>
          <span style="display:block;overflow-wrap:anywhere">${esc(v.product || "")}</span>
        </span>
        <span class="row wrap" style="gap:6px">${chips}</span>
        <span class="row" style="gap:6px">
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

  list.addEventListener("click", async (e) => {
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
