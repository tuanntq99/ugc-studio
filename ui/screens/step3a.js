import { h } from "../lib/dom.js";
import { PACE_LABELS, beatSummary, formatBeatsText, rankPatternsForCategory, validatePatternForm } from "../lib/patternfmt.js";

/** Tên chung cho state bước ③: chọn nhân vật/bối cảnh, công thức kịch bản, hướng kể. */
export const newS3 = (pid) => ({
  pid, char: null, location: null, chars: null,
  patternId: "", patterns: null, refs: [], productCategory: "",
  angles: null, sel: -1, busy: false, error: "",
});

const DEFAULT_BEATS_TEXT = [
  "talk|2.2-3.0|hoi|hook|Nêu vấn đề từ facts và cầm sản phẩm",
  "action|2.0-2.8|haohung|demo|Đưa sản phẩm rõ nhãn gần ống kính",
  "talk|2.4-3.1|nhonhe|facts|Đọc đúng 1-2 thông tin từ nhãn",
  "talk|2.0-2.7|chot|cta|Mời bấm giỏ hàng góc trái xem chi tiết",
].join("\n");

export async function ensureS3(ctx) {
  const st = ctx.state;
  if (!st.s3 || st.s3.pid !== st.product) st.s3 = newS3(st.product);
  const s3 = st.s3;
  if (!s3.chars) {
    const [lc, set, lp, lr, prod] = await Promise.all([
      ctx.api.list_chars(),
      ctx.api.get_settings(),
      ctx.api.list_patterns ? ctx.api.list_patterns() : Promise.resolve({ patterns: [] }),
      ctx.api.list_pattern_refs ? ctx.api.list_pattern_refs() : Promise.resolve({ refs: [] }),
      ctx.api.get_product && st.product ? ctx.api.get_product(st.product) : Promise.resolve(null),
    ]);
    s3.chars = lc && !lc.error ? lc.chars : [];
    s3.charsError = lc && lc.error ? lc.error.message : "";
    s3.productCategory = prod && !prod.error ? (prod.product?.category || prod.category || "") : "";
    const rawPats = lp && !lp.error && Array.isArray(lp.patterns) ? lp.patterns : [];
    s3.patterns = rankPatternsForCategory(rawPats, s3.productCategory);
    s3.refs = lr && !lr.error && Array.isArray(lr.refs) ? lr.refs : [];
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
  const selPat = h("select", { id: "pattern", "aria-label": "Công thức kịch bản" });
  const managePat = h("button", { type: "button", class: "btn-ghost btn-sm", id: "manage-patterns" }, "+ Quản lý / Thêm công thức");
  const patPreview = h("div", { id: "pattern-preview", class: "card flat col", hidden: true, style: "padding:12px;gap:8px;background:var(--bg2)" });
  const go = h("button", { type: "button", class: "btn", id: "suggest" }, s3.angles ? "Gợi ý lại" : "Gợi ý hướng kể");
  const goChars = h("button", { type: "button", class: "btn-ghost btn-sm", hidden: true, onclick: () => ctx.go("#chars") }, "Mở Nhân vật & Giọng");
  const err = h("div", { class: "alert row wrap", role: "alert", id: "err3a", hidden: true, style: "gap:10px;align-items:center" });
  const errTxt = h("span", { class: "grow" });
  err.append(errTxt, goChars);
  const jobhost = h("div", { id: "jobhost" });
  const cards = h("div", { class: "col", id: "angles", role: "group", "aria-label": "Các hướng kể" });
  const editor = h("section", { class: "card col", id: "angle-edit", "aria-label": "Sửa hướng đã chọn", hidden: true });
  const pick = h("section", { class: "card col", "aria-label": "Nhân vật, bối cảnh và công thức kịch bản" },
    h("div", { class: "row wrap" },
      h("div", { class: "grow" }, h("label", { class: "lbl", htmlFor: "char" }, "Nhân vật"), selChar),
      h("div", { class: "grow" }, h("label", { class: "lbl", htmlFor: "loc" }, "Bối cảnh"), selLoc)),
    h("div", { class: "col", style: "gap:6px" },
      h("div", { class: "row wrap", style: "align-items:flex-end;gap:10px" },
        h("div", { class: "grow" },
          h("label", { class: "lbl", htmlFor: "pattern" }, "Công thức kịch bản (tùy chọn)"),
          selPat),
        managePat),
      patPreview),
    h("div", { class: "row wrap" }, go, h("span", { class: "faint", id: "kfhint" }, "Chọn nhân vật, bối cảnh và (nếu muốn) công thức rồi bấm Gợi ý hướng kể.")), jobhost);
  wiz.main.append(pick, err, cards, editor);
  wiz.aside.textContent = "Claude đề xuất 2–3 hướng kể dựa trên facts của sản phẩm. Bạn là người chọn; có thể sửa hook và dàn ý trước khi viết storyboard. Không dùng lời chứng thực giả.";

  const showErr = (m, { charsLink = false } = {}) => {
    errTxt.textContent = m || "";
    goChars.hidden = !charsLink;
    err.hidden = !m;
  };
  if (s3.charsError) showErr(s3.charsError);

  function drawPatternPreview() {
    patPreview.textContent = "";
    const list = Array.isArray(s3.patterns) ? s3.patterns : [];
    const pat = list.find((p) => p.id === s3.patternId);
    patPreview.hidden = !pat;
    if (!pat) return;
    const items = [
      h("div", { class: "row wrap", style: "gap:6px;align-items:center" },
        h("b", {}, pat.name),
        pat.recommended ? h("span", { class: "chip ok" }, "Hợp ngành") : null,
        h("span", { class: "chip" }, `Nhịp: ${PACE_LABELS[pat.pace_hint] || pat.pace_hint}`),
        h("span", { class: "chip" }, beatSummary(pat.beats))),
      pat.hooks && pat.hooks.length ? h("div", { class: "faint" }, h("b", {}, "Hook mẫu: "), pat.hooks.slice(0, 2).join(" / ")) : null,
      h("div", { class: "row wrap", style: "gap:6px" },
        (pat.beats || []).map((b, i) => h("span", { class: `chip ${b.type}` }, `${i + 1}. ${b.role} (${b.dur_range[0]}–${b.dur_range[1]}s)`))),
      pat.avoid && pat.avoid.length ? h("div", { class: "faint" }, "Tránh: ", pat.avoid.join("; ")) : null,
    ].filter(Boolean);
    patPreview.append(...items);
  }

  function fillSelects() {
    selChar.textContent = "";
    for (const c of s3.chars) selChar.append(h("option", { value: c.id, selected: c.id === s3.char }, c.name === c.id ? c.id : `${c.name} (${c.id})`));
    const c = s3.chars.find((x) => x.id === s3.char);
    selLoc.textContent = "";
    for (const l of (c ? c.locations : [])) selLoc.append(h("option", { value: l, selected: l === s3.location }, l));
    selPat.textContent = "";
    selPat.append(h("option", { value: "", selected: !s3.patternId }, "Mặc định (không dùng công thức)"));
    for (const p of (s3.patterns || [])) {
      const label = p.recommended ? `${p.name} (Hợp ngành)` : p.name;
      selPat.append(h("option", { value: p.id, selected: p.id === s3.patternId }, label));
    }
    drawPatternPreview();
    go.disabled = s3.busy || !s3.char || !s3.location;
    selChar.disabled = selLoc.disabled = selPat.disabled = managePat.disabled = s3.busy;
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
  selPat.addEventListener("change", () => { s3.patternId = selPat.value; resetAngles(); drawPatternPreview(); });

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

  async function refreshPatterns(selectId = null) {
    if (!ctx.api.list_patterns) return;
    const lp = await ctx.api.list_patterns();
    if (lp && !lp.error && Array.isArray(lp.patterns)) {
      s3.patterns = rankPatternsForCategory(lp.patterns, s3.productCategory);
      if (selectId !== null) s3.patternId = selectId;
      else if (s3.patternId && !s3.patterns.some((p) => p.id === s3.patternId)) s3.patternId = "";
      fillSelects();
    }
  }

  function openPatternModal() {
    const pats = s3.patterns || [];
    const cur = pats.find((p) => p.id === s3.patternId) || null;
    const ov = ctx.dialog(`<div role="dialog" aria-labelledby="pat-dlg-h" class="card col" style="max-width:680px;width:calc(100% - 32px);max-height:90vh;overflow:auto">
      <div class="row" style="align-items:center">
        <h2 id="pat-dlg-h" class="grow">Kho công thức kịch bản</h2>
        <button type="button" class="btn-ghost btn-sm" id="pat-new">+ Mẫu mới</button>
      </div>
      <div id="pat-list" class="row wrap" style="gap:6px"></div>
      <div id="pat-ref-bar" class="row wrap" style="gap:8px;align-items:center" hidden>
        <select id="pat-ref-sel" aria-label="Video mẫu từ rea-video" class="grow"></select>
        <button type="button" class="btn-ghost btn-sm" id="pat-draft-ref">Tạo nháp từ video mẫu</button>
      </div>
      <div id="pat-err" class="alert" role="alert" hidden></div>
      <div class="row wrap">
        <div class="grow"><label class="lbl" for="pat-id">Mã công thức (slug)</label><input id="pat-id" type="text" placeholder="vd: review-my-pham"></div>
        <div class="grow"><label class="lbl" for="pat-pace">Nhịp gợi ý</label>
          <select id="pat-pace"><option value="sat">Sát</option><option value="gon">Gọn</option><option value="vua">Vừa</option></select>
        </div>
      </div>
      <div><label class="lbl" for="pat-name">Tên hiển thị</label><input id="pat-name" type="text" placeholder="Mở vấn đề -> Đọc facts -> CTA"></div>
      <div><label class="lbl" for="pat-cats">Ngành phù hợp (phân cách dấu phẩy)</label><input id="pat-cats" type="text" value="chung"></div>
      <div><label class="lbl" for="pat-hooks">Khung hook mẫu (mỗi dòng 1 câu, không lời chứng thực giả)</label><textarea id="pat-hooks" rows="2"></textarea></div>
      <div><label class="lbl" for="pat-beats">Chuỗi nhịp cảnh (loại|min-max|mood|vai trò|hướng dẫn)</label><textarea id="pat-beats" rows="4"></textarea></div>
      <div class="row wrap">
        <div class="grow"><label class="lbl" for="pat-style">Văn phong (mỗi dòng 1 ý)</label><textarea id="pat-style" rows="2"></textarea></div>
        <div class="grow"><label class="lbl" for="pat-avoid">Tránh (mỗi dòng 1 ý)</label><textarea id="pat-avoid" rows="2"></textarea></div>
      </div>
      <div class="row wrap" style="justify-content:flex-end;gap:8px">
        <button type="button" class="btn-ghost" id="pat-del" hidden>Xóa công thức</button>
        <span class="grow"></span>
        <button type="button" class="btn-ghost" id="pat-close">Đóng</button>
        <button type="button" class="btn" id="pat-save">Lưu công thức</button>
      </div>
    </div>`);

    const $ = (q) => ov.querySelector(q);
    const listBox = $("#pat-list"), errBox = $("#pat-err");
    const fId = $("#pat-id"), fPace = $("#pat-pace"), fName = $("#pat-name"), fCats = $("#pat-cats");
    const fHooks = $("#pat-hooks"), fBeats = $("#pat-beats"), fStyle = $("#pat-style"), fAvoid = $("#pat-avoid");
    const delBtn = $("#pat-del"), saveBtn = $("#pat-save");
    let sourceRefs = [];
    let delArmed = false;

    const showDlgErr = (m) => { errBox.textContent = m || ""; errBox.hidden = !m; };
    const loadToForm = (p) => {
      showDlgErr("");
      delArmed = false;
      delBtn.textContent = "Xóa công thức";
      if (!p) {
        fId.value = ""; fName.value = ""; fCats.value = s3.productCategory || "chung"; fPace.value = "sat";
        fHooks.value = ""; fBeats.value = DEFAULT_BEATS_TEXT; fStyle.value = ""; fAvoid.value = "";
        sourceRefs = []; delBtn.hidden = true; return;
      }
      fId.value = p.id || "";
      fName.value = p.name || "";
      fCats.value = (p.categories || ["chung"]).join(", ");
      fPace.value = p.pace_hint || "sat";
      fHooks.value = (p.hooks || []).join("\n");
      fBeats.value = formatBeatsText(p.beats || []);
      fStyle.value = (p.style_notes || []).join("\n");
      fAvoid.value = (p.avoid || []).join("\n");
      sourceRefs = Array.isArray(p.source_refs) ? [...p.source_refs] : [];
      delBtn.hidden = !pats.some((x) => x.id === p.id);
    };

    for (const p of pats) {
      listBox.append(h("button", { type: "button", class: "btn-ghost btn-sm", onclick: () => loadToForm(p) }, p.name));
    }
    if (s3.refs && s3.refs.length) {
      $("#pat-ref-bar").hidden = false;
      const rsel = $("#pat-ref-sel");
      for (const r of s3.refs) rsel.append(h("option", { value: r.slug }, `${r.slug} (${r.category}, ${r.shot_count} cảnh)`));
      $("#pat-draft-ref").onclick = async () => {
        if (!ctx.api.draft_pattern_from_refs) return;
        const sl = rsel.value;
        const pidDraft = fId.value.trim() || `mau-${sl}`;
        const r = await ctx.api.draft_pattern_from_refs([sl], pidDraft, fName.value.trim() || `Mẫu từ ${sl}`, s3.productCategory || "chung");
        if (r && r.error) { showDlgErr(r.error.message); return; }
        if (r && r.pattern) loadToForm(r.pattern);
      };
    }

    loadToForm(cur);
    $("#pat-new").onclick = () => { loadToForm(null); fId.focus(); };
    $("#pat-close").onclick = () => ctx.closeDialog();
    delBtn.onclick = async () => {
      const pid = fId.value.trim();
      if (!pid || !ctx.api.delete_pattern) return;
      if (!delArmed) { delArmed = true; delBtn.textContent = "Bấm lại để xóa (.bak)"; return; }
      const r = await ctx.api.delete_pattern(pid);
      if (r && r.error) { showDlgErr(r.error.message); return; }
      await refreshPatterns("");
      ctx.closeDialog();
      ctx.toast(`Đã xóa công thức ${pid} (có bản sao lưu .bak).`);
    };
    saveBtn.onclick = async () => {
      const v = validatePatternForm({
        id: fId.value, name: fName.value, categoriesText: fCats.value, pace_hint: fPace.value,
        hooksText: fHooks.value, beatsText: fBeats.value, styleText: fStyle.value, avoidText: fAvoid.value,
        source_refs: sourceRefs,
      });
      if (!v.ok) { showDlgErr(v.error); return; }
      if (!ctx.api.save_pattern) { showDlgErr("Backend chưa hỗ trợ lưu công thức."); return; }
      saveBtn.disabled = true;
      try {
        const r = await ctx.api.save_pattern(v.data.id, v.data, true);
        if (r && r.error) { showDlgErr(r.error.message); return; }
        await refreshPatterns(v.data.id);
        ctx.closeDialog();
        ctx.toast(`Đã lưu công thức "${v.data.name}".`);
      } finally { saveBtn.disabled = false; }
    };
  }
  managePat.addEventListener("click", openPatternModal);

  async function suggest() {
    if (s3.busy) return;
    showErr(""); s3.busy = true; fillSelects();
    s3.angles = null; s3.sel = -1; st.angle = null; drawAngles(); wiz.refresh();
    try {
      const r = await ctx.api.suggest_angles(st.product, s3.char, s3.location, s3.patternId || null);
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
