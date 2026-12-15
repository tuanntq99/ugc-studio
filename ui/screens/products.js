import { esc } from "../esc.js";
import { ico } from "../icons.js";
import { loadImage } from "../lib/img.js";

export async function render(ctx, el) {
  const r = await ctx.api.list_products();
  const [vr] = await Promise.all([ctx.api.list_videos()]);
  const prods = (r && r.products) || [];
  const counts = {};
  for (const v of (vr && vr.videos) || []) counts[v.product] = (counts[v.product] || 0) + 1;
  const cats = [...new Set(prods.map((x) => x.category).filter(Boolean))].sort();

  el.innerHTML = `<div class="page">
    <div class="row"><h1 class="grow">Sản phẩm</h1><button type="button" class="btn" id="add">${ico("plus")} Thêm sản phẩm</button></div>
    ${r && r.error ? `<div class="alert" role="alert">${esc(r.error.message)}</div>` : ""}
    <div class="row wrap">
      <div style="flex:1;min-width:220px"><label class="lbl" for="q">Tìm kiếm</label><input type="search" id="q" placeholder="Tên sản phẩm"></div>
      <div style="width:220px"><label class="lbl" for="cat">Ngành</label><select id="cat"><option value="">Tất cả</option>${cats.map((c) => `<option>${esc(c)}</option>`).join("")}</select></div>
    </div>
    <div id="list"></div></div>`;

  const list = el.querySelector("#list");
  const openDetail = (id) => ctx.go(`#products/${encodeURIComponent(id)}`);
  const draw = () => {
    const q = el.querySelector("#q").value.trim().toLowerCase();
    const cat = el.querySelector("#cat").value;
    const shown = prods.filter((x) => (!q || String(x.name).toLowerCase().includes(q) || x.id.includes(q)) && (!cat || x.category === cat));
    if (!prods.length) {
      list.innerHTML = `<div class="drop"><p class="muted">Chưa có sản phẩm nào.</p><button type="button" class="btn" id="add2">${ico("plus")} Thêm sản phẩm</button></div>`;
      list.querySelector("#add2").addEventListener("click", add);
      return;
    }
    if (!shown.length) { list.innerHTML = '<p class="muted" role="status">Không có sản phẩm khớp bộ lọc.</p>'; return; }
    list.innerHTML = `<div class="grid">${shown.map((x) => `
      <article class="card col">
        <div class="slot sq" data-thumb="${esc(x.id)}" style="overflow:hidden;cursor:pointer" aria-hidden="true">${esc((x.name || "?").trim().charAt(0).toUpperCase())}</div>
        <h3 style="overflow-wrap:anywhere;cursor:pointer" data-open="${esc(x.id)}">${esc(x.name)}</h3>
        <div class="row wrap"><span class="muted">${esc(x.category || "Chưa có ngành")}</span><span class="chip">${counts[x.id] || 0} video</span></div>
        <div class="row" style="margin-top:auto"><button type="button" class="btn-ghost btn-sm grow" data-edit="${esc(x.id)}">Xem / Sửa</button><button type="button" class="btn btn-sm grow" data-new="${esc(x.id)}" style="min-height:44px">Video mới</button></div>
      </article>`).join("")}</div>`;
    list.querySelectorAll("[data-new]").forEach((b) => b.addEventListener("click", () => { ctx.resetWizard({ product: b.dataset.new, step1Done: true }); ctx.go("#new/3a"); }));
    list.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => openDetail(b.dataset.edit)));
    list.querySelectorAll("[data-open]").forEach((h) => h.addEventListener("click", () => openDetail(h.dataset.open)));
    list.querySelectorAll("[data-thumb]").forEach((slot) => {
      const p = shown.find((x) => x.id === slot.dataset.thumb);
      slot.addEventListener("click", () => openDetail(slot.dataset.thumb));
      if (!p || !p.thumb) return;
      loadImage(ctx.api, p.thumb, "data").then((im) => {
        if (!slot.isConnected || !im || !im.data_url) return;
        slot.textContent = "";
        const img = document.createElement("img");
        img.src = im.data_url;
        img.alt = "";
        img.style.cssText = "width:100%;height:100%;object-fit:contain;display:block";
        slot.append(img);
      });
    });
  };
  const add = () => { ctx.resetWizard(); ctx.go("#new/1"); };
  el.querySelector("#add").addEventListener("click", add);
  el.querySelector("#q").addEventListener("input", draw);
  el.querySelector("#cat").addEventListener("change", draw);
  draw();
}
