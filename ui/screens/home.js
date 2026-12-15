import { esc } from "../esc.js";
import { ico } from "../icons.js";
import { loadImage } from "../lib/img.js";

export async function render(ctx, el) {
  const [p, v, aj] = await Promise.all([
    ctx.api.list_products(),
    ctx.api.list_videos(),
    ctx.api.active_jobs ? ctx.api.active_jobs().catch(() => null) : Promise.resolve(null),
  ]);
  if (!el.isConnected) return;
  const prods = (p && p.products) || [];
  const vids = (v && v.videos) || [];
  const jobs = (aj && aj.jobs) || [];
  const err = (p && p.error) || (v && v.error);

  const start = `
    <section class="card col" aria-labelledby="start-h">
      <h2 id="start-h">Bắt đầu nhanh</h2>
      <div class="drop">
        <p class="muted">${prods.length ? "Thêm sản phẩm mới hoặc chọn sản phẩm sẵn có để dựng video mới." : "Chưa có sản phẩm nào. Thêm sản phẩm đầu tiên để bắt đầu."}</p>
        <div class="row wrap" style="gap:10px;justify-content:center">
          <button type="button" class="btn" id="add">${ico("plus")} Thêm sản phẩm</button>
          ${prods.length ? `<a class="btn-ghost" href="#products">${ico("video", 16)} Tạo từ sản phẩm có sẵn</a>` : ""}
        </div>
      </div>
    </section>`;

  const runBar = jobs.length
    ? `<section class="card row wrap" aria-labelledby="run-h" style="gap:12px">
        <span class="chip run" id="run-h">Đang chạy (${jobs.length})</span>
        <span class="grow" style="font-weight:700">${jobs.map((j) => esc(j.label)).join(" · ")}</span>
      </section>`
    : `<div class="row wrap" style="gap:10px;padding:2px 4px">
        <span class="chip">Tác vụ nền: rảnh</span>
        <span class="faint">Không có việc nền nào đang chạy.</span>
      </div>`;

  let html = `<div class="page"><h1>Trang chủ</h1>${err ? `<div class="alert" role="alert">${esc(err.message)}</div>` : ""}`;
  if (!prods.length && !vids.length) {
    html += runBar + start;
  } else {
    html += `${runBar}
    <section class="card col" aria-labelledby="cont-h">
      <div class="row"><h2 id="cont-h" class="grow">Video gần đây</h2><a class="btn-ghost btn-sm" href="#videos">Tất cả (${vids.length})</a></div>
      ${vids.length ? vids.slice(-3).reverse().map((x) => `
        <div class="row" style="gap:12px">
          <span class="slot tall" ${x.thumb ? `data-hthumb="${esc(x.thumb)}"` : ""} style="overflow:hidden;flex:0 0 auto" aria-hidden="true">9:16</span>
          <div class="grow" style="min-width:0"><strong style="overflow-wrap:anywhere">${esc(x.id)}</strong><div class="muted">${esc(x.product || "")}</div></div>
          <button type="button" class="btn-ghost btn-sm" data-open-vid="${esc(x.id)}">Mở</button>
        </div>`).join("") : '<p class="muted">Chưa có video nào.</p>'}
    </section>
    ${start}
    <section class="col" aria-labelledby="recent-h"><h2 id="recent-h">Sản phẩm gần đây</h2><div class="grid">${
      prods.slice(-4).reverse().map((x) => `
        <a class="card col" style="text-decoration:none;color:inherit" href="#products/${encodeURIComponent(x.id)}">
          <div class="slot sq" ${x.thumb ? `data-pthumb="${esc(x.thumb)}"` : ""} style="overflow:hidden" aria-hidden="true">${esc((x.name || "?").trim().charAt(0).toUpperCase())}</div>
          <strong style="overflow-wrap:anywhere">${esc(x.name)}</strong>
          <span class="muted">${esc(x.category || "Chưa có ngành")}</span>
        </a>`).join("")
    }</div></section>`;
  }
  el.innerHTML = html + "</div>";
  el.querySelector("#add").addEventListener("click", () => { ctx.resetWizard(); ctx.go("#new/1"); });

  el.querySelectorAll("[data-open-vid]").forEach((b) => b.addEventListener("click", async () => {
    const vid = b.dataset.openVid;
    b.disabled = true;
    const info = await ctx.api.video_info(vid);
    b.disabled = false;
    if (!info || info.error) { ctx.toast("Không mở được video này."); return; }
    ctx.state.video = { id: info.vid, shots: info.shots };
    ctx.state.product = info.product || null;
    ctx.state.kf = null;
    ctx.state.render = null;
    ctx.go(info.mp4 || info.interrupted ? "#new/5" : "#new/4");
  }));

  el.querySelectorAll("[data-hthumb]").forEach((slot) => {
    loadImage(ctx.api, slot.dataset.hthumb, "data").then((im) => {
      if (!slot.isConnected || !im || !im.data_url) return;
      slot.textContent = "";
      const img = document.createElement("img");
      img.src = im.data_url;
      img.alt = "";
      img.style.cssText = "width:100%;height:100%;object-fit:cover;display:block";
      slot.append(img);
    });
  });

  el.querySelectorAll("[data-pthumb]").forEach((slot) => {
    loadImage(ctx.api, slot.dataset.pthumb, "data").then((im) => {
      if (!slot.isConnected || !im || !im.data_url) return;
      slot.textContent = "";
      const img = document.createElement("img");
      img.src = im.data_url;
      img.alt = "";
      img.style.cssText = "width:100%;height:100%;object-fit:contain;display:block";
      slot.append(img);
    });
  });
}
