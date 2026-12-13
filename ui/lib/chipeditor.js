import { addChip, editChip, removeChip } from "./chips.js";

/**
 * Danh sách chip sửa được: gõ trực tiếp vào chip để sửa, nút × xóa, ô cuối để thêm (Enter hoặc nút Thêm).
 * Mọi chữ vào DOM qua textContent / .value. `items` được giữ bên ngoài; onChange(list) khi đổi.
 */
export function chipEditor(host, { id, label, items, tone = "", onChange }) {
  let list = [...items];
  host.textContent = "";
  const lab = document.createElement("div");
  lab.className = "lbl"; lab.id = `${id}-lab`; lab.textContent = label;
  const wrap = document.createElement("div");
  wrap.className = "chips"; wrap.setAttribute("role", "group"); wrap.setAttribute("aria-labelledby", lab.id);
  const add = document.createElement("div");
  add.className = "row"; add.style.marginTop = "8px";
  const inp = document.createElement("input");
  inp.type = "text"; inp.id = `${id}-new`; inp.autocomplete = "off"; inp.setAttribute("aria-label", `Thêm vào ${label}`);
  const btn = document.createElement("button");
  btn.type = "button"; btn.className = "btn-sm"; btn.textContent = "Thêm";
  const err = document.createElement("div");
  err.className = "err"; err.setAttribute("role", "alert");
  add.append(inp, btn);
  host.append(lab, wrap, add, err);

  const emit = () => { if (onChange) onChange([...list]); };
  function draw(focusIdx) {
    wrap.textContent = "";
    list.forEach((t, i) => {
      const c = document.createElement("span");
      c.className = `chip edit ${tone}`.trim();
      const ci = document.createElement("textarea");
      ci.rows = 1; ci.value = t; ci.setAttribute("aria-label", `${label}: ${t}`);
      const fit = () => { ci.style.height = "auto"; ci.style.height = `${ci.scrollHeight}px`; };
      ci.addEventListener("input", fit);
      requestAnimationFrame(fit);
      ci.addEventListener("change", () => { list = editChip(list, i, ci.value); emit(); draw(); });
      ci.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); ci.blur(); } });
      const x = document.createElement("button");
      x.type = "button"; x.textContent = "×"; x.setAttribute("aria-label", `Xóa ${t}`);
      x.addEventListener("click", () => { list = removeChip(list, i); emit(); draw(Math.min(i, list.length - 1)); });
      c.append(ci, x);
      wrap.append(c);
    });
    if (focusIdx != null && focusIdx >= 0) { const b = wrap.querySelectorAll("button")[focusIdx]; if (b) b.focus(); else inp.focus(); }
    else if (focusIdx === -1) inp.focus();
  }
  function commit() {
    const r = addChip(list, inp.value);
    err.textContent = r.error || "";
    if (r.error) { inp.focus(); return; }
    list = r.list; inp.value = ""; emit(); draw(); inp.focus();
  }
  btn.addEventListener("click", commit);
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } });
  draw();
  return { get: () => [...list] };
}
