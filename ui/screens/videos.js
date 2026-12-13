import { esc } from "../esc.js";
import { videoChips } from "../lib/renderfmt.js";
import { listChip } from "../lib/policyfmt.js";

export async function render(ctx, el) {
  const r = await ctx.api.list_videos();
  const vids = (r && r.videos) || [];
  // list_videos không có mp4/interrupted: hỏi từng video để vẽ chip ④⑤ đúng thực tế.
  const infos = await Promise.all(vids.map((v) => ctx.api.video_info(v.id).catch(() => null)));
  el.innerHTML = `<div class="page">
    <style>
      .vrow{display:flex;align-items:center;gap:14px;flex-wrap:wrap;width:100%;text-align:left;background:none;border:0;border-top:1px solid var(--line);padding:12px 14px;min-height:56px;font:inherit;color:inherit;cursor:pointer}
      .vrow:first-child{border-top:0}
      .vrow:hover{background:var(--surf2)}
      .vrow:focus-visible{outline:2px solid var(--ink);outline-offset:-2px}
    </style>
    <div class="row"><h1 class="grow">Video</h1></div>
    ${r && r.error ? `<div class="alert" role="alert">${esc(r.error.message)}</div>` : ""}
    <div style="width:260px"><label class="lbl" for="flt">Lọc theo trạng thái</label>
      <select id="flt"><option value="">Tất cả</option><option value="script">Đã có kịch bản</option></select></div>
    <div id="list"></div></div>`;
  const list = el.querySelector("#list");
  const draw = () => {
    if (!vids.length) {
      list.innerHTML = `<div class="drop"><p class="muted">Chưa có video nào.</p><button type="button" class="btn" id="new">Video mới</button></div>`;
      list.querySelector("#new").addEventListener("click", () => { ctx.resetWizard(); ctx.go("#new/1"); });
      return;
    }
    list.innerHTML = `<div class="card flat" style="padding:0;overflow:hidden">${vids.map((v, i) => {
      const info = infos[i] && !infos[i].error ? infos[i] : null;
      const pc = listChip(info && info.policy !== undefined ? info.policy : v.policy);
      const chips = [...videoChips(info), ...(pc ? [pc] : [])].map((c) => `<span class="chip ${c.cls}">${esc(c.text)}</span>`).join("");
      return `<button type="button" class="vrow" data-vid="${esc(v.id)}">
        <span class="slot tall" aria-hidden="true">9:16</span>
        <span style="flex:1 1 240px;min-width:0;display:block">
          <strong>${esc(v.id)}</strong>
          <span class="faint" style="display:block">${esc(v.char || "")}${v.location ? " · " + esc(v.location) : ""}</span>
          <span style="display:block;overflow-wrap:anywhere">${esc(v.product || "")}</span>
        </span>
        <span class="row wrap">${chips}</span></button>`;
    }).join("")}</div>`;
  };
  el.querySelector("#flt").addEventListener("change", draw);
  draw();

  list.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-vid]");
    if (!btn) return;
    const vid = btn.dataset.vid;
    btn.disabled = true;
    const info = await ctx.api.video_info(vid);
    btn.disabled = false;
    if (!info || info.error) { ctx.toast("Không mở được video này."); return; }
    ctx.state.video = { id: info.vid, shots: info.shots };
    ctx.state.product = info.product || null;
    ctx.state.kf = null;
    ctx.state.render = null;
    ctx.go(info.mp4 || info.interrupted ? "#new/5" : "#new/4");
  });
}
