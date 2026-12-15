import { h } from "../lib/dom.js";

/** Tên chung cho state bước ③: chọn nhân vật/bối cảnh, danh sách hướng kể, hướng đang chọn. */
export const newS3 = (pid) => ({ pid, char: null, location: null, chars: null, angles: null, sel: -1, busy: false, error: "" });

export async function ensureS3(ctx) {
  const st = ctx.state;
  if (!st.s3 || st.s3.pid !== st.product) st.s3 = newS3(st.product);
  const s3 = st.s3;
  if (!s3.chars) {
    const [lc, set] = await Promise.all([ctx.api.list_chars(), ctx.api.get_settings()]);
    s3.chars = lc && !lc.error ? lc.chars : [];
    s3.charsError = lc && lc.error ? lc.error.message : "";
    const prefC = set && !set.error ? set.last_char : null;
    const prefL = set && !set.error ? set.last_location : null;
    const c = s3.chars.find((x) => x.id === prefC) || s3.chars[0];
    if (c) { s3.char = c.id; s3.location = c.locations.includes(prefL) ? prefL : c.locations[0] || null; }
  }
  return s3;
}

/** Bước ③a Hướng kể. */
export async function render(ctx, wiz) {
  const st = ctx.state;
  wiz.main.append(h("h1", {}, "③ Hướng kể"));
  const s3 = await ensureS3(ctx);
  if (!wiz.main.isConnected) return;

  const selChar = h("select", { id: "char", "aria-label": "Nhân vật" });
  const selLoc = h("select", { id: "loc", "aria-label": "Bối cảnh" });
  const go = h("button", { type: "button", class: "btn", id: "suggest" }, s3.angles ? "Gợi ý lại" : "Gợi ý hướng kể");
  const goChars = h("button", { type: "button", class: "btn-ghost btn-sm", hidden: true, onclick: () => ctx.go("#chars") }, "Mở Nhân vật & Giọng");
  const err = h("div", { class: "alert row wrap", role: "alert", id: "err3a", hidden: true, style: "gap:10px;align-items:center" });
  const errTxt = h("span", { class: "grow" });
  err.append(errTxt, goChars);
  const jobhost = h("div", { id: "jobhost" });
  const cards = h("div", { class: "col", id: "angles", role: "group", "aria-label": "Các hướng kể" });
  const editor = h("section", { class: "card col", id: "angle-edit", "aria-label": "Sửa hướng đã chọn", hidden: true });
  const pick = h("section", { class: "card col", "aria-label": "Nhân vật và bối cảnh" },
    h("div", { class: "row wrap" },
      h("div", { class: "grow" }, h("label", { class: "lbl", htmlFor: "char" }, "Nhân vật"), selChar),
      h("div", { class: "grow" }, h("label", { class: "lbl", htmlFor: "loc" }, "Bối cảnh"), selLoc)),
    h("div", { class: "row wrap" }, go, h("span", { class: "faint", id: "kfhint" }, "Chọn nhân vật và bối cảnh rồi bấm Gợi ý hướng kể.")), jobhost);
  wiz.main.append(pick, err, cards, editor);
  wiz.aside.textContent = "Claude đề xuất 2–3 hướng kể dựa trên facts của sản phẩm. Bạn là người chọn; có thể sửa hook và dàn ý trước khi viết storyboard. Không dùng lời chứng thực giả.";

  const showErr = (m, { charsLink = false } = {}) => {
    errTxt.textContent = m || "";
    goChars.hidden = !charsLink;
    err.hidden = !m;
  };
  if (s3.charsError) showErr(s3.charsError);

  function fillSelects() {
    selChar.textContent = "";
    for (const c of s3.chars) selChar.append(h("option", { value: c.id, selected: c.id === s3.char }, c.name === c.id ? c.id : `${c.name} (${c.id})`));
    const c = s3.chars.find((x) => x.id === s3.char);
    selLoc.textContent = "";
    for (const l of (c ? c.locations : [])) selLoc.append(h("option", { value: l, selected: l === s3.location }, l));
    go.disabled = s3.busy || !s3.char || !s3.location;
    selChar.disabled = selLoc.disabled = s3.busy;
  }
  function remember() { ctx.api.set_settings({ last_char: s3.char, last_location: s3.location }); }
  function resetAngles() { s3.angles = null; s3.sel = -1; st.angle = null; drawAngles(); wiz.refresh(); }
  selChar.addEventListener("change", () => {
    s3.char = selChar.value;
    const c = s3.chars.find((x) => x.id === s3.char);
    s3.location = c && c.locations[0] || null;
    resetAngles(); fillSelects(); remember();
  });
  selLoc.addEventListener("change", () => { s3.location = selLoc.value; resetAngles(); fillSelects(); remember(); });

  function choose(i) {
    s3.sel = i; st.angle = s3.angles[i];
    drawAngles(); drawEditor(); wiz.refresh();
    cards.querySelectorAll("button.pick")[i].focus();
  }

  function drawAngles() {
    cards.textContent = "";
    if (!s3.angles) { editor.hidden = true; return; }
    s3.angles.forEach((a, i) => {
      const on = s3.sel === i;
      const btn = h("button", { type: "button", class: "pick", "aria-pressed": on ? "true" : "false", onclick: () => choose(i),
        style: `display:flex;flex-direction:column;align-items:flex-start;gap:6px;width:100%;min-height:44px;text-align:left;font:inherit;color:inherit;background:transparent;border:0;padding:0;cursor:pointer` },
        h("span", { class: "row wrap", style: "gap:8px" },
          h("h3", {}, a.title), h("span", { class: "chip" }, `≈ ${a.est_s} giây`), on ? h("span", { class: "chip ok" }, "Đã chọn") : null),
        h("span", {}, h("b", {}, "Hook: "), a.hook),
        h("ol", { style: "margin:0;padding-left:20px" }, a.outline.map((o) => h("li", {}, o))),
        h("span", { class: "faint" }, a.why));
      cards.append(h("article", { class: "card", style: `border:2px solid ${on ? "var(--pri)" : "var(--line)"}` }, btn));
    });
    drawEditor();
  }

  function drawEditor() {
    editor.textContent = "";
    const a = s3.angles && s3.sel >= 0 ? s3.angles[s3.sel] : null;
    editor.hidden = !a;
    if (!a) return;
    const hook = h("input", { type: "text", id: "hook", value: a.hook });
    const out = h("textarea", { id: "outline", rows: 6, value: a.outline.join("\n") });
    hook.addEventListener("input", () => { a.hook = hook.value; });
    out.addEventListener("input", () => { a.outline = out.value.split("\n").map((x) => x.trim()).filter(Boolean); });
    editor.append(h("h3", {}, "Sửa hướng đã chọn"),
      h("div", {}, h("label", { class: "lbl", htmlFor: "hook" }, "Hook (câu mở)"), hook),
      h("div", {}, h("label", { class: "lbl", htmlFor: "outline" }, "Dàn ý (mỗi ý một dòng)"), out),
      h("p", { class: "faint" }, "Sửa xong bấm “Tiếp tục” để Claude viết storyboard theo hướng này."));
  }

  async function suggest() {
    if (s3.busy) return;
    showErr(""); s3.busy = true; fillSelects();
    s3.angles = null; s3.sel = -1; st.angle = null; drawAngles(); wiz.refresh();
    try {
      const r = await ctx.api.suggest_angles(st.product, s3.char, s3.location);
      if (r.error) { showErr(r.error.message); return; }
      const res = await ctx.poll(r.job, { host: jobhost, label: "Claude đang đề xuất hướng kể" });
      if (res.state === "cancelled") { showErr("Đã hủy."); return; }
      if (res.state !== "done") { showErr((res.error && res.error.message) || "Không gợi ý được. Thử lại."); return; }
      s3.angles = res.result.angles;
      remember();
    } finally {
      s3.busy = false;
      if (wiz.main.isConnected) { fillSelects(); drawAngles(); wiz.refresh(); }
    }
  }
  go.addEventListener("click", () => { go.textContent = "Gợi ý lại"; suggest(); });

  fillSelects();
  if (!s3.chars.length) { showErr(s3.charsError || "Chưa có nhân vật nào. Hãy tạo nhân vật trước khi làm video.", { charsLink: true }); return; }
  if (!s3.location) { showErr("Nhân vật chưa có bối cảnh. Hãy thêm ít nhất 1 ảnh bối cảnh ở Nhân vật & Giọng.", { charsLink: true }); return; }
  if (s3.angles) { go.textContent = "Gợi ý lại"; drawAngles(); wiz.refresh(); }
}
