import { esc } from "../esc.js";
import { fmtNum, fmtElapsed } from "../format.js";
import { boxSize, defaultBox, sizeWarning } from "../lib/box.js";
import { createBoxEditor, BOX_COLORS } from "../lib/boxeditor.js";
import { chipEditor } from "../lib/chipeditor.js";
import { ask } from "../lib/dialog.js";
import { isSkuKey, suggestSkuKey } from "../lib/ids.js";
import { clearImageCache, loadImage } from "../lib/img.js";
import { bgToggleLabel } from "../lib/productfmt.js";

export const newS2 = (pid, images) => ({
  pid, images, cur: 0, det: {}, boxes: [], nextId: 1, phase: "pick", skus: null, research: null, product: null, edits: null, info: {},
});

/** Bước ② Asset + thông tin. */
export function render(ctx, wiz) {
  const st = ctx.state;
  const s1 = st.s1;
  if (!s1 || !s1.chosen) {
    wiz.main.innerHTML = `<h1></h1><div class="card flat col"><p class="muted" role="status"></p><a class="btn-ghost" href="#new/1">← Về bước ① Sản phẩm</a></div>`;
    wiz.main.querySelector("h1").textContent = "② Asset + thông tin";
    wiz.main.querySelector("p").textContent = "Chưa có sản phẩm đang làm dở trong phiên này. Hãy chọn sản phẩm ở bước ① trước.";
    wiz.aside.textContent = "";
    wiz.blocked = true; wiz.refresh();
    return;
  }
  if (!st.s2 || st.s2.pid !== s1.id) st.s2 = newS2(s1.id, s1.chosen.images);
  const s2 = st.s2;
  const pid = s2.pid;
  let editor = null;

  wiz.main.innerHTML = `
    <h1>② Asset + thông tin</h1>
    <p class="muted">Mã sản phẩm: <b class="mono" id="pidv"></b></p>
    <section class="card col" aria-label="Ảnh gốc và khung khoanh" id="pick-card">
      <div class="row wrap" id="tabs" role="group" aria-label="Chọn ảnh gốc"></div>
      <div id="detstat"></div>
      <div id="editor"></div>
      <p class="faint">Kéo 4 góc của khung, hoặc Tab tới một góc rồi dùng phím mũi tên (1 px, giữ Shift 10 px).</p>
      <div class="row wrap"><button type="button" class="btn-ghost" id="addbox">+ Thêm khung</button></div>
      <div id="cards" class="col"></div>
      <div class="err" id="err-pick" role="alert"></div>
      <div class="row wrap"><button type="button" class="btn" id="saveskus">Lưu ảnh SKU và nghiên cứu</button><span class="faint" id="sk-hint"></span></div>
      <div id="jobhost"></div>
    </section>
    <section id="saved"></section>`;
  wiz.main.querySelector("#pidv").textContent = pid;
  const $ = (id) => wiz.main.querySelector("#" + id);

  // ---------- khung & thẻ ----------
  const cur = () => s2.images[s2.cur];
  const boxesHere = () => s2.boxes.filter((b) => b.image === cur());
  const accepted = () => s2.boxes.filter((b) => b.status === "accepted");
  const label = (b) => `Khung ${s2.boxes.indexOf(b) + 1} · ${b.label}`;

  function editorList() {
    return boxesHere().map((b) => ({ id: b.id, box: b.box, color: b.color, label: label(b), dim: b.status === "rejected" }));
  }

  async function showImage() {
    $("tabs").textContent = "";
    if (s2.images.length > 1) {
      s2.images.forEach((rel, i) => {
        const t = document.createElement("button");
        t.type = "button"; t.className = "btn-sm"; t.textContent = `Ảnh ${i + 1}`;
        t.setAttribute("aria-pressed", String(i === s2.cur));
        if (i === s2.cur) t.style.borderColor = "var(--pri)";
        t.addEventListener("click", () => { s2.cur = i; showImage(); });
        $("tabs").append(t);
      });
    }
    const r = await loadImage(ctx.api, cur());
    if (!r || r.error) { $("editor").innerHTML = `<div class="alert" role="alert"></div>`; $("editor").firstChild.textContent = (r && r.error && r.error.message) || "Không mở được ảnh."; return; }
    s2.info[cur()] = { w: r.w, h: r.h };
    editor = createBoxEditor($("editor"), {
      url: r.data_url, w: r.w, h: r.h, alt: "Ảnh gốc sản phẩm",
      onChange: (id, box) => { const b = s2.boxes.find((x) => x.id === id); if (b) { b.box = box; updateInfo(b); } },
    });
    if (!s2.det[cur()]) await detect(); else { editor.setBoxes(editorList()); drawCards(); }
  }

  async function detect() {
    const img = cur();
    const host = $("detstat");
    const line = document.createElement("div");
    line.className = "jobline"; line.setAttribute("role", "status");
    const t0 = Date.now();
    line.innerHTML = `<span class="grow"><span>Đang khoanh sản phẩm trong ảnh</span> · <span data-k="c">0 s</span></span>`;
    host.textContent = ""; host.append(line);
    const tick = setInterval(() => { line.querySelector('[data-k="c"]').textContent = fmtElapsed((Date.now() - t0) / 1000); }, 500);
    let r;
    try { r = await ctx.api.detect(img); } finally { clearInterval(tick); line.remove(); }
    s2.det[img] = true;
    if (r.error) {
      const a = document.createElement("div"); a.className = "alert warn"; a.setAttribute("role", "alert");
      a.textContent = r.error.message + " Bạn vẫn có thể bấm “+ Thêm khung” và tự kéo khung.";
      host.append(a);
    } else {
      r.boxes.forEach((d) => {
        const id = s2.nextId++;
        s2.boxes.push({ id, image: img, box: d.box.map(Math.round), label: d.label || "sản phẩm", score: d.score, status: "pending", key: "", color: BOX_COLORS[(id - 1) % BOX_COLORS.length] });
      });
      if (!r.boxes.length) { const a = document.createElement("div"); a.className = "alert warn"; a.textContent = "Chưa khoanh được sản phẩm nào. Bấm “+ Thêm khung” và tự kéo khung."; host.append(a); }
    }
    if (img === cur() && editor) { editor.setBoxes(editorList()); drawCards(); }
  }

  $("addbox").addEventListener("click", () => {
    const d = s2.info[cur()];
    if (!d) return;
    const id = s2.nextId++;
    s2.boxes.push({ id, image: cur(), box: defaultBox(d.w, d.h), label: "tự thêm", score: null, status: "pending", key: "", color: BOX_COLORS[(id - 1) % BOX_COLORS.length] });
    editor.setBoxes(editorList()); drawCards();
    const first = wiz.main.querySelector(`[data-box="${id}"] button`);
    if (first) first.focus();
  });

  function cardHtml(b) {
    const accepted_ = b.status === "accepted";
    return `<article class="card flat col" data-box="${b.id}" aria-label="${esc(label(b))}">
      <div class="row wrap"><span class="swatch" style="background:${b.color}" aria-hidden="true"></span><b class="grow">${esc(label(b))}</b>
        ${b.score != null ? `<span class="chip">Độ chắc ${esc(fmtNum(b.score, 2))}</span>` : ""}
        <span class="chip ${accepted_ ? "ok" : b.status === "rejected" ? "bad" : ""}">${accepted_ ? "Đã nhận" : b.status === "rejected" ? "Đã bỏ" : "Chờ bạn chọn"}</span></div>
      <p class="mono muted" data-k="info"></p>
      <div data-k="warn"></div>
      ${accepted_ ? `<div><label class="lbl" for="key-${b.id}">Khóa SKU (a-z, 0-9, - hoặc _)</label><input type="text" id="key-${b.id}" value="${esc(b.key)}" autocomplete="off" spellcheck="false"><div class="err" data-k="kerr" role="alert"></div></div>` : ""}
      <div class="row"><button type="button" class="btn-sm grow" data-act="accept" aria-pressed="${accepted_}">Nhận</button><button type="button" class="btn-sm grow" data-act="reject" aria-pressed="${b.status === "rejected"}">Bỏ</button></div>
    </article>`;
  }

  function updateInfo(b) {
    const card = wiz.main.querySelector(`[data-box="${b.id}"]`);
    if (!card) return;
    const [w, h] = boxSize(b.box);
    card.querySelector('[data-k="info"]').textContent = `x ${fmtNum(b.box[0])}–${fmtNum(b.box[2])}, y ${fmtNum(b.box[1])}–${fmtNum(b.box[3])} (${fmtNum(w)} × ${fmtNum(h)} px)`;
    const wn = sizeWarning(b.box);
    const host = card.querySelector('[data-k="warn"]');
    host.textContent = "";
    if (wn) { const a = document.createElement("div"); a.className = "alert warn"; a.textContent = wn; host.append(a); }
  }

  function validateKeys() {
    let ok = accepted().length > 0;
    const seen = new Set();
    for (const b of accepted()) {
      const el = wiz.main.querySelector(`[data-box="${b.id}"] [data-k="kerr"]`);
      let msg = "";
      if (!isSkuKey(b.key)) msg = "Khóa chỉ gồm chữ thường, số, - hoặc _ và không để trống.";
      else if (seen.has(b.key)) msg = "Khóa này bị trùng với SKU khác.";
      seen.add(b.key);
      if (el) el.textContent = msg;
      if (msg) ok = false;
    }
    $("saveskus").disabled = !ok || s2.phase !== "pick";
    $("sk-hint").textContent = accepted().length ? `Đã nhận ${accepted().length} SKU.` : "Bấm “Nhận” ở khung đúng để tạo SKU.";
    return ok;
  }

  function drawCards() {
    const host = $("cards");
    host.innerHTML = boxesHere().map(cardHtml).join("");
    for (const b of boxesHere()) {
      const card = host.querySelector(`[data-box="${b.id}"]`);
      updateInfo(b);
      card.querySelector('[data-act="accept"]').addEventListener("click", () => {
        if (b.status === "accepted") b.status = "pending";
        else { b.status = "accepted"; if (!b.key) b.key = suggestSkuKey(b.label, accepted().map((x) => x.key).filter(Boolean)); }
        editor.setBoxes(editorList()); drawCards();
        const nb = wiz.main.querySelector(`[data-box="${b.id}"] [data-act="accept"]`); if (nb) nb.focus();
      });
      card.querySelector('[data-act="reject"]').addEventListener("click", () => {
        b.status = b.status === "rejected" ? "pending" : "rejected";
        editor.setBoxes(editorList()); drawCards();
        const nb = wiz.main.querySelector(`[data-box="${b.id}"] [data-act="reject"]`); if (nb) nb.focus();
      });
      const k = card.querySelector(`#key-${b.id}`);
      if (k) k.addEventListener("input", () => { b.key = k.value.trim(); validateKeys(); });
    }
    validateKeys();
  }

  // ---------- lưu SKU + nghiên cứu ----------
  const exists = (files) => ask(ctx, {
    title: "File đã có, ghi đè?",
    lines: ["Các file sau đã có trong thư mục sản phẩm. Nếu ghi đè, mỗi file cũ được sao lưu thành bản .bak (kèm giờ) trước khi ghi."],
    files, ok: "Ghi đè (có sao lưu)", cancel: "Hủy, giữ nguyên",
  });

  $("saveskus").addEventListener("click", async () => {
    if (!validateKeys()) return;
    $("err-pick").textContent = "";
    const skus = {};
    for (const b of accepted()) skus[b.key] = { image: b.image, box: b.box };
    $("saveskus").disabled = true;
    let r = await ctx.api.save_skus(pid, skus, false);
    if (r.exists) {
      if (!(await exists(r.files))) { validateKeys(); return; }
      r = await ctx.api.save_skus(pid, skus, true);
    }
    if (r.error) { $("err-pick").textContent = r.error.message; validateKeys(); return; }
    s2.skus = r.skus; s2.cleaned = r.cleaned || {}; s2.phase = "saved"; s2.research = null; s2.product = null; s2.edits = null;
    ctx.markSaved();
    drawSaved(); drawInfo();
    await runResearch();
  });

  async function runResearch() {
    const host = $("jobhost");
    const r = await ctx.api.research(Object.keys(s2.skus));
    if (r.error) { s2.researchErr = r.error.message; drawSaved(); return; }
    const res = await ctx.poll(r.job, { host, label: "Đang nghiên cứu sản phẩm" });
    if (res.state !== "done") { s2.researchErr = (res.error && res.error.message) || "Nghiên cứu không xong."; drawSaved(); return; }
    s2.researchErr = null;
    s2.research = res.result;
    const pv = await ctx.api.preview_product(pid);
    if (pv.error) { s2.researchErr = pv.error.message; drawSaved(); return; }
    s2.product = pv.product;
    s2.edits = {
      name: pv.product.name, category: pv.product.category, can_stand: pv.product.can_stand !== false,
      facts: [...pv.product.facts.items],
      banned: [...pv.product.banned_phrases], promo: [...pv.product.promo.items], disclaimer: pv.product.disclaimer || "",
    };
    ctx.markSaved();
    drawSaved(); drawInfo();
  }

  // ---------- SKU đã lưu ----------
  async function drawSaved() {
    const host = $("saved");
    if (s2.phase === "pick") { host.innerHTML = ""; $("pick-card").hidden = false; return; }
    $("pick-card").hidden = true;
    host.innerHTML = `<section class="card col" aria-label="SKU đã lưu"><div class="row"><h2 class="grow">SKU đã lưu</h2><button type="button" class="btn-ghost" id="redo">Chọn lại SKU</button></div><div id="skulist" class="col"></div><div id="rjob"></div><div id="rerr"></div></section>`;
    host.querySelector("#redo").addEventListener("click", () => {
      s2.phase = "pick"; s2.skus = null; s2.research = null; s2.product = null; s2.edits = null; s2.researchErr = null;
      st.product = null; wiz.blocked = true; wiz.refresh(); drawSaved(); drawInfo(); showImage();
    });
    const list = host.querySelector("#skulist");
    for (const [key, a] of Object.entries(s2.skus)) {
      const b = s2.boxes.find((x) => x.status === "accepted" && x.key === key);
      const row = document.createElement("article");
      row.className = "row";
      row.style.alignItems = "flex-start";
      const th = document.createElement("img");
      th.className = "sku-th"; th.alt = `Ảnh vuông 1x1 của ${key}`;
      const thRef = document.createElement("img");
      thRef.className = "sku-th"; thRef.alt = `Ảnh đã cắt của ${key}`;
      const info = document.createElement("div");
      info.className = "grow col"; info.style.gap = "4px";
      const noun = s2.research && s2.research.skus[key] ? s2.research.skus[key].noun : null;
      let cleaned = Boolean(s2.cleaned && s2.cleaned[key]);
      info.innerHTML = `<b class="mono" data-k="k"></b><span class="muted" data-k="n"></span><span class="faint mono" data-k="p"></span>`;
      info.querySelector('[data-k="k"]').textContent = key;
      info.querySelector('[data-k="n"]').textContent = noun ? `Gọi là: ${noun}` : "Đang chờ Claude đặt tên gọi…";
      info.querySelector('[data-k="p"]').textContent = `${a.ref} · ${cleaned ? "đã tách nền trắng" : "ảnh gốc"}`;
      const bgBtn = document.createElement("button");
      bgBtn.type = "button"; bgBtn.className = "btn-sm btn-ghost"; bgBtn.style.alignSelf = "flex-start";
      bgBtn.textContent = bgToggleLabel(cleaned);
      bgBtn.addEventListener("click", async () => {
        bgBtn.disabled = true;
        const tr = await ctx.api.toggle_sku_bg(pid, key, !cleaned);
        bgBtn.disabled = false;
        if (!tr || tr.error) { ctx.toast((tr && tr.error && tr.error.message) || "Không đổi được nền ảnh."); return; }
        cleaned = !!tr.cleaned;
        if (!s2.cleaned) s2.cleaned = {};
        s2.cleaned[key] = cleaned;
        clearImageCache();
        loadImage(ctx.api, a.compose_ref, "data").then((r) => { if (r && r.data_url) th.src = r.data_url; });
        loadImage(ctx.api, a.ref, "data").then((r) => { if (r && r.data_url) thRef.src = r.data_url; });
        info.querySelector('[data-k="p"]').textContent = `${a.ref} · ${cleaned ? "đã tách nền trắng" : "ảnh gốc"}`;
        bgBtn.textContent = bgToggleLabel(cleaned);
      });
      info.append(bgBtn);
      if (b) { const w = sizeWarning(b.box); if (w) { const al = document.createElement("div"); al.className = "alert warn"; al.textContent = w; info.append(al); } }
      row.append(thRef, th, info);
      list.append(row);
      loadImage(ctx.api, a.ref, "data").then((r) => { if (r && r.data_url) thRef.src = r.data_url; });
      loadImage(ctx.api, a.compose_ref, "data").then((r) => { if (r && r.data_url) th.src = r.data_url; });
    }
    if (s2.researchErr) {
      const e = host.querySelector("#rerr");
      e.innerHTML = `<div class="alert" role="alert"></div><button type="button" class="btn-ghost" id="retry" style="margin-top:8px">Thử nghiên cứu lại</button>`;
      e.querySelector(".alert").textContent = s2.researchErr;
      e.querySelector("#retry").addEventListener("click", async () => { e.textContent = ""; s2.researchErr = null; await runResearch(); });
    }
    wiz.blocked = st.product !== pid; wiz.refresh();
  }

  // ---------- cột phải: thông tin ----------
  function drawInfo() {
    const a = wiz.aside;
    a.classList.remove("muted");
    if (!s2.edits) {
      a.innerHTML = `<p class="muted"></p>`;
      a.firstChild.textContent = s2.phase === "pick"
        ? "Khoanh và nhận SKU ở bên trái. Sau khi lưu ảnh, Claude sẽ nghiên cứu và điền thông tin sản phẩm ở đây để bạn sửa."
        : "Claude đang nghiên cứu sản phẩm. Thông tin sẽ hiện ở đây khi xong.";
      return;
    }
    const e = s2.edits;
    a.innerHTML = `<div class="col">
      <div><label class="lbl" for="e-name">Tên sản phẩm</label><input type="text" id="e-name"></div>
      <div><label class="lbl" for="e-cat">Ngành</label><input type="text" id="e-cat"></div>
      <label class="row" style="gap:8px;align-items:center;cursor:pointer"><input type="checkbox" id="e-stand"><span>Sản phẩm tự đứng được trên mặt bàn</span></label>
      <div id="c-facts"></div>
      <p class="faint" id="f-src"></p>
      <div id="c-ban"></div>
      <div id="c-promo"></div>
      <div class="alert warn" role="note" id="promo-warn"></div>
      <div><label class="lbl" for="e-dis">Disclaimer (ghi vào caption.txt, không chèn vào hình)</label><textarea id="e-dis" rows="3"></textarea></div>
      <div id="rules"></div>
      <button type="button" class="btn" id="commit">Chốt sản phẩm</button>
      <div class="err" id="err-commit" role="alert"></div>
    </div>`;
    const q = (id) => a.querySelector("#" + id);
    q("e-name").value = e.name; q("e-cat").value = e.category; q("e-stand").checked = e.can_stand !== false; q("e-dis").value = e.disclaimer;
    q("e-name").addEventListener("input", () => { e.name = q("e-name").value; });
    q("e-cat").addEventListener("input", () => { e.category = q("e-cat").value; });
    q("e-stand").addEventListener("change", () => { e.can_stand = q("e-stand").checked; });
    q("e-dis").addEventListener("input", () => { e.disclaimer = q("e-dis").value; });
    chipEditor(q("c-facts"), { id: "facts", label: "Facts (chỉ ý có thật trên nhãn / trang chính thức)", items: e.facts, onChange: (l) => { e.facts = l; } });
    q("f-src").textContent = s2.product.facts.source ? `Nguồn facts: ${s2.product.facts.source}` : "";
    chipEditor(q("c-ban"), { id: "ban", label: "Cụm cấm (không dùng trong lời thoại)", items: e.banned, tone: "bad", onChange: (l) => { e.banned = l; } });
    chipEditor(q("c-promo"), { id: "promo", label: "Khuyến mãi", items: e.promo, tone: "warn", onChange: (l) => { e.promo = l; } });
    q("promo-warn").textContent = "Khuyến mãi có thể đã hết hạn. " + (s2.product.promo.note || "Hỏi lại người bán trước khi đăng.");
    if (s2.product.rules && s2.product.rules.length) {
      const r = q("rules");
      const t = document.createElement("div"); t.className = "lbl"; t.textContent = "Quy tắc Claude đề xuất";
      const ul = document.createElement("ul"); ul.style.cssText = "margin:0;padding-left:20px"; ul.className = "muted";
      s2.product.rules.forEach((x) => { const li = document.createElement("li"); li.textContent = x; ul.append(li); });
      r.append(t, ul);
    }
    q("commit").addEventListener("click", commit);
  }

  function assemble() {
    const e = s2.edits;
    const p = JSON.parse(JSON.stringify(s2.product));
    p.name = e.name.trim() || p.name;
    p.category = e.category.trim() || p.category;
    p.can_stand = e.can_stand !== false;
    p.facts.items = [...e.facts];
    p.banned_phrases = [...e.banned];
    p.promo.items = [...e.promo];
    p.promo.verify = true;
    if (e.disclaimer.trim()) p.disclaimer = e.disclaimer.trim(); else delete p.disclaimer;
    return p;
  }

  let committing = false;
  async function commit() {
    if (committing || !s2.edits) return;
    committing = true;
    const btn = wiz.aside.querySelector("#commit"), err = wiz.aside.querySelector("#err-commit");
    err.textContent = ""; btn.disabled = true;
    try {
      const product = assemble();
      let r = await ctx.api.save_product(pid, product, false);
      if (r.exists) {
        const yes = await ask(ctx, {
          title: "Sản phẩm này đã có, ghi đè?",
          lines: [`Đã có hồ sơ sản phẩm “${pid}” (products/${pid}/product.json).`, "Nếu ghi đè, hồ sơ cũ được sao lưu thành file .bak (kèm giờ) cùng thư mục trước khi ghi, không mất."],
          ok: "Ghi đè (có sao lưu)", cancel: "Hủy, giữ nguyên",
        });
        if (!yes) return;
        r = await ctx.api.save_product(pid, product, true);
      }
      if (r.error) { err.textContent = r.error.message; return; }
      st.product = pid;
      ctx.markSaved();
      ctx.toast(`Đã lưu ${r.path}`);
      wiz.note.textContent = `Đã lưu ${r.path}`;
      wiz.blocked = false; wiz.refresh();
      wiz.next.focus();
    } finally { committing = false; btn.disabled = false; }
  }
  const onSave = () => { if (document.body.contains(wiz.main) && s2.edits) commit(); else document.removeEventListener("ugc:save", onSave); };
  document.addEventListener("ugc:save", onSave);

  // ---------- khởi động ----------
  wiz.blocked = st.product !== pid; wiz.refresh();
  drawInfo();
  if (s2.phase === "pick") showImage(); else { $("pick-card").hidden = true; drawSaved(); }
}
