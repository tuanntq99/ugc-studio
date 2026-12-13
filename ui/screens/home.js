import { esc } from "../esc.js";
import { ico } from "../icons.js";

export async function render(ctx, el) {
  const [p, v] = await Promise.all([ctx.api.list_products(), ctx.api.list_videos()]);
  const prods = (p && p.products) || [];
  const vids = (v && v.videos) || [];
  const err = (p && p.error) || (v && v.error);
  const start = `
    <section class="card col" aria-labelledby="start-h">
      <h2 id="start-h">Bắt đầu nhanh</h2>
      <div class="drop">
        <p class="muted">${prods.length ? "Thêm sản phẩm mới bằng ảnh hoặc link." : "Chưa có sản phẩm nào. Thêm sản phẩm đầu tiên để bắt đầu."}</p>
        <button type="button" class="btn" id="add">${ico("plus")} Thêm sản phẩm</button>
      </div>
    </section>`;
  let html = `<div class="page"><h1>Trang chủ</h1>${err ? `<div class="alert" role="alert">${esc(err.message)}</div>` : ""}`;
  if (!prods.length && !vids.length) {
    html += start;
  } else {
    html += `<div class="row wrap" style="align-items:stretch;gap:18px">
      <section class="card col grow" aria-labelledby="cont-h"><h2 id="cont-h">Làm tiếp</h2>${
        vids.length ? vids.slice(-3).reverse().map((x) => `<div class="row"><span class="slot tall" aria-hidden="true">9:16</span><div class="grow"><strong>${esc(x.id)}</strong><div class="muted">${esc(x.product || "")}</div></div><a class="btn-ghost" href="#videos">Xem</a></div>`).join("") : '<p class="muted">Chưa có video dở.</p>'}</section>
      <section class="card col grow" aria-labelledby="run-h"><h2 id="run-h">Đang chạy</h2><p class="muted">Không có việc nền nào đang chạy.</p></section>
    </div>
    ${start}
    <section class="col" aria-labelledby="recent-h"><h2 id="recent-h">Sản phẩm gần đây</h2><div class="grid">${
      prods.slice(-4).reverse().map((x) => `<a class="card col" style="text-decoration:none;color:inherit" href="#products"><div class="slot sq" aria-hidden="true">${esc((x.name || "?").trim().charAt(0).toUpperCase())}</div><strong>${esc(x.name)}</strong><span class="muted">${esc(x.category || "")}</span></a>`).join("")
    }</div></section>`;
  }
  el.innerHTML = html + "</div>";
  el.querySelector("#add").addEventListener("click", () => { ctx.resetWizard(); ctx.go("#new/1"); });
}
