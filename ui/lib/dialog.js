import { esc } from "../esc.js";

/**
 * Hộp thoại hỏi có/không. Mọi chữ truyền vào đều qua esc().
 * opts: {title, lines: [chữ thường], files: [tên file], ok, cancel, danger} -> Promise<boolean>.
 */
export function ask(ctx, { title, lines = [], files = [], ok = "Đồng ý", cancel = "Hủy" }) {
  return new Promise((resolve) => {
    const list = files.length ? `<ul class="mono" style="margin:8px 0;padding-left:20px;overflow-wrap:anywhere">${files.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : "";
    const ov = ctx.dialog(`
      <div role="dialog" aria-labelledby="dlg-t" class="card col" style="max-width:520px;width:calc(100% - 48px)">
        <h2 id="dlg-t">${esc(title)}</h2>
        ${lines.map((l) => `<p>${esc(l)}</p>`).join("")}${list}
        <div class="row" style="justify-content:flex-end">
          <button type="button" class="btn-ghost" data-k="no">${esc(cancel)}</button>
          <button type="button" class="btn" data-k="yes">${esc(ok)}</button>
        </div>
      </div>`);
    const done = (v) => { ctx.closeDialog(); document.removeEventListener("keydown", onKey, true); resolve(v); };
    const onKey = (e) => { if (e.key === "Escape") done(false); };
    document.addEventListener("keydown", onKey, true);
    ov.querySelector('[data-k="no"]').addEventListener("click", () => done(false));
    ov.querySelector('[data-k="yes"]').addEventListener("click", () => done(true));
    ov.querySelector('[data-k="yes"]').focus();
  });
}
