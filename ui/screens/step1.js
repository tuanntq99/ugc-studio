import { esc } from "../esc.js";
import { ico } from "../icons.js";
import { fmtNum } from "../format.js";
import { isSlug, slugify, uniqueId } from "../lib/ids.js";
import { loadImage } from "../lib/img.js";

const MAX_IMAGES = 10;
const MAX_BYTES = 20 * 1024 * 1024;

export const newS1 = () => ({
  images: [], link: "", name: "", pasted: "", result: null, dismissed: [], manual: false,
  chosen: null, id: "", idTouched: false, overwriteOk: false, existing: [],
});

function readDataUrl(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(fr.result);
    fr.onerror = () => reject(fr.error);
    fr.readAsDataURL(file);
  });
}

/** Bước ① Sản phẩm. */
export function render(ctx, wiz) {
  const st = ctx.state;
  if (!st.s1) st.s1 = newS1();
  const s1 = st.s1;
  let busy = false;

  wiz.main.innerHTML = `
    <h1>① Sản phẩm</h1>
    <section class="card col" aria-label="Đầu vào">
      <div class="drop" id="zone">
        <p class="muted">Kéo ảnh vào đây, nhấn <b>Ctrl+V</b> để dán, hoặc chọn từ máy (tối đa ${MAX_IMAGES} ảnh jpg, png, webp).</p>
        <button type="button" class="btn-ghost" id="pick">${ico("plus", 18)} Chọn ảnh</button>
        <div class="thumbs" id="thumbs" aria-live="polite"></div>
      </div>
      <div class="err" id="err-img" role="alert"></div>
      <div>
        <label class="lbl" for="link">Link sản phẩm (không bắt buộc nếu đã có ảnh)</label>
        <input type="text" id="link" inputmode="url" autocomplete="off" placeholder="https://...">
        <div class="err" id="err-link" role="alert"></div>
      </div>
      <div>
        <label class="lbl" for="pname">Tên sản phẩm (không bắt buộc)</label>
        <input type="text" id="pname" autocomplete="off">
      </div>
      <div id="pasted-box" hidden>
        <label class="lbl" for="pasted">Dán mô tả sản phẩm</label>
        <textarea id="pasted" rows="5"></textarea>
        <p class="faint" id="pasted-hint"></p>
      </div>
      <div class="row wrap"><button type="button" class="btn" id="analyze">Phân tích</button><span class="faint">Ảnh được chép sang thư mục tạm, đổi tên trung tính, rồi mới gửi Claude.</span></div>
      <div id="jobhost"></div>
      <div class="err" id="err-run" role="alert"></div>
    </section>
    <section id="chosen"></section>`;
  wiz.aside.innerHTML = `<div class="col"><p class="muted" id="aside-hint">Claude đề xuất 1–3 sản phẩm khớp. Bạn là người chọn, app không tự chốt.</p><div id="cands" class="col"></div></div>`;
  wiz.aside.classList.remove("muted");

  const $ = (id) => wiz.main.querySelector("#" + id);
  const link = $("link"), pname = $("pname"), pasted = $("pasted");
  link.value = s1.link; pname.value = s1.name; pasted.value = s1.pasted;
  link.addEventListener("input", () => { s1.link = link.value; $("err-link").textContent = ""; });
  pname.addEventListener("input", () => { s1.name = pname.value; });
  pasted.addEventListener("input", () => { s1.pasted = pasted.value; });

  function showPasted(hint) {
    $("pasted-box").hidden = false;
    if (hint) $("pasted-hint").textContent = hint;
  }
  if (s1.manual || (s1.result && s1.result.blocked_pages.length)) {
    showPasted(s1.result && s1.result.blocked_pages.length ? `Không mở được: ${s1.result.blocked_pages.join(", ")}. Hãy dán mô tả sản phẩm vào đây rồi phân tích lại.` : "");
  }

  // ---- ảnh ----
  function drawThumbs() {
    const box = $("thumbs");
    box.textContent = "";
    s1.images.forEach((im, i) => {
      const d = document.createElement("div");
      d.className = "thumb";
      if (im.blob) { const img = document.createElement("img"); img.src = im.blob; img.alt = ""; d.append(img); }
      const nm = document.createElement("span");
      nm.className = "nm"; nm.textContent = im.name;
      const rm = document.createElement("button");
      rm.type = "button"; rm.className = "btn-sm"; rm.textContent = "Bỏ";
      rm.setAttribute("aria-label", `Bỏ ảnh ${im.name}`);
      rm.addEventListener("click", () => { s1.images.splice(i, 1); drawThumbs(); });
      d.append(nm, rm);
      box.append(d);
    });
  }
  const imgErr = (m) => { $("err-img").textContent = m || ""; };

  async function addFiles(files) {
    imgErr("");
    for (const f of files) {
      if (s1.images.length >= MAX_IMAGES) { imgErr(`Tối đa ${MAX_IMAGES} ảnh`); break; }
      if (f.size > MAX_BYTES) { imgErr(`${f.name || "Ảnh"}: lớn hơn 20 MB`); continue; }
      if (f.type && !/^image\/(jpeg|png|webp)$/.test(f.type)) { imgErr(`${f.name || "Ảnh"}: chỉ nhận ảnh jpg, png hoặc webp`); continue; }
      try {
        const r = await ctx.api.add_image(f.name || "ảnh dán", await readDataUrl(f));
        if (r.error) { imgErr(r.error.message); continue; }
        s1.images.push({ token: r.token, name: r.name, blob: URL.createObjectURL(f) });
      } catch (_) { imgErr("Không đọc được ảnh này."); }
    }
    drawThumbs();
  }

  const zone = $("zone");
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); addFiles([...(e.dataTransfer?.files || [])]); });
  const onPaste = (e) => {
    if (!document.body.contains(zone)) { document.removeEventListener("paste", onPaste); return; }
    const files = [...(e.clipboardData?.files || [])].filter((f) => f.type.startsWith("image/"));
    if (files.length) { e.preventDefault(); addFiles(files); }
  };
  document.addEventListener("paste", onPaste);
  $("pick").addEventListener("click", async () => {
    imgErr("");
    const r = await ctx.api.pick_images();
    if (r.error) { imgErr(r.error.message); return; }
    for (const im of r.images || []) {
      if (s1.images.length >= MAX_IMAGES) { imgErr(`Tối đa ${MAX_IMAGES} ảnh`); break; }
      const item = { token: im.token, name: im.name, blob: null };
      s1.images.push(item);
      ctx.api.stage_picked(im.token).then((stg) => {
        if (!stg || stg.error || !stg.image) return null;
        return loadImage(ctx.api, stg.image, "tmp");
      }).then((loaded) => {
        if (loaded && loaded.data_url && document.body.contains(zone)) {
          item.blob = loaded.data_url;
          drawThumbs();
        }
      });
    }
    drawThumbs();
  });
  drawThumbs();

  // ---- phân tích ----
  function resetChoice() {
    s1.chosen = null; s1.overwriteOk = false; st.step1Done = false; st.s2 = null; st.product = null;
  }
  $("analyze").addEventListener("click", async () => {
    if (busy) return;
    $("err-img").textContent = ""; $("err-link").textContent = ""; $("err-run").textContent = "";
    busy = true; $("analyze").disabled = true;
    try {
      const r = await ctx.api.analyze(s1.images.map((i) => i.token), s1.link.trim(), s1.name.trim(), s1.pasted);
      if (r.error) {
        const m = r.error.message || "";
        $(/link/i.test(m) ? "err-link" : /ảnh/i.test(m) ? "err-img" : "err-run").textContent = m;
        return;
      }
      resetChoice(); s1.result = null; s1.dismissed = []; drawCands(); drawChosen(); wiz.refresh();
      const res = await ctx.poll(r.job, { host: $("jobhost"), label: "Đang nhận diện sản phẩm" });
      if (res.state !== "done") { $("err-run").textContent = (res.error && res.error.message) || "Không nhận diện được. Thử lại."; return; }
      s1.result = res.result; s1.manual = false;
      if (res.result.blocked_pages.length) showPasted(`Không mở được: ${res.result.blocked_pages.join(", ")}. Hãy dán mô tả sản phẩm vào đây rồi phân tích lại.`);
      drawCands();
    } finally {
      busy = false; $("analyze").disabled = false;
      $("analyze").textContent = s1.result ? "Phân tích lại" : "Phân tích";
    }
  });
  if (s1.result) $("analyze").textContent = "Phân tích lại";

  // ---- ứng viên (cột phải) ----
  function drawCands() {
    const host = wiz.aside.querySelector("#cands");
    host.textContent = "";
    const res = s1.result;
    if (!res) return;
    const hint = wiz.aside.querySelector("#aside-hint");
    const shown = res.candidates.map((c, i) => [c, i]).filter(([, i]) => !s1.dismissed.includes(i));
    hint.textContent = res.candidates.length
      ? "Bạn là người chọn: bấm “Dùng bản này” ở đúng sản phẩm, hoặc bỏ cái sai."
      : "Claude chưa nhận ra sản phẩm nào. Hãy tự nhập tên và dán mô tả.";
    host.innerHTML = shown.map(([c, i]) => {
      const pct = Math.round(Number(c.confidence || 0) * 100);
      const chosen = s1.chosen && s1.chosen.index === i;
      return `<article class="card flat col cand" aria-label="Ứng viên ${i + 1}">
        <h3>${esc(c.name)}</h3>
        <div class="row wrap"><span class="chip ${pct >= 60 ? "ok" : "warn"}">Độ khớp ${esc(fmtNum(pct))}%</span>${chosen ? '<span class="chip ok">Đã chọn</span>' : ""}</div>
        <p class="ev muted">${esc(c.evidence)}</p>
        ${c.question ? `<p class="ev"><b>Claude hỏi:</b> ${esc(c.question)}</p>` : ""}
        ${c.source_url ? `<p class="faint mono" style="overflow-wrap:anywhere">Nguồn: ${esc(c.source_url)}</p>` : ""}
        <div class="row"><button type="button" class="btn grow" data-use="${i}">Dùng bản này</button><button type="button" class="btn-ghost" data-drop="${i}" aria-label="Bỏ ứng viên ${esc(c.name)}">Bỏ</button></div>
      </article>`;
    }).join("") + `<button type="button" class="btn-ghost" id="manual">Không phải — tôi tự nhập</button>`;
    host.querySelectorAll("[data-use]").forEach((b) => b.addEventListener("click", () => choose(Number(b.dataset.use), b)));
    host.querySelectorAll("[data-drop]").forEach((b) => b.addEventListener("click", () => { s1.dismissed.push(Number(b.dataset.drop)); drawCands(); }));
    host.querySelector("#manual").addEventListener("click", () => {
      s1.manual = true;
      showPasted("Gõ tên sản phẩm ở ô trên và/hoặc dán mô tả, rồi bấm “Phân tích lại”.");
      pname.focus();
    });
  }

  async function choose(index, btn) {
    btn.disabled = true;
    const r = await ctx.api.choose_candidate(index);
    btn.disabled = false;
    if (r.error) { $("err-run").textContent = r.error.message; return; }
    const lp = await ctx.api.list_products();
    s1.existing = (lp.products || []).map((p) => p.id);
    s1.chosen = { index, cand: r.chosen, images: r.images, warnings: r.warnings || [] };
    s1.id = slugify(r.chosen.name).split("-").slice(0, 6).join("-");
    s1.idTouched = false; s1.overwriteOk = false;
    st.step1Done = true; st.s2 = null; st.product = null;
    ctx.markSaved();
    drawCands(); drawChosen(true); wiz.refresh();
  }

  // ---- đã chọn + mã sản phẩm ----
  function idState() {
    const exists = s1.existing.includes(s1.id);
    const valid = isSlug(s1.id);
    return { valid, exists, ok: valid && (!exists || s1.overwriteOk) };
  }
  function syncNext() { wiz.blocked = !(s1.chosen && idState().ok); wiz.refresh(); }

  async function drawChosen(focus) {
    const host = $("chosen");
    if (!s1.chosen) { host.innerHTML = ""; wiz.blocked = true; wiz.refresh(); return; }
    const c = s1.chosen;
    host.innerHTML = `<section class="card col" aria-label="Sản phẩm đã chọn">
      <div class="row"><span class="chip ok">${ico("check", 14)} Đã chọn</span><h2 class="grow" style="overflow-wrap:anywhere" id="cname"></h2><button type="button" class="btn-ghost" id="rechoose">Chọn lại</button></div>
      <div class="thumbs" id="cthumbs"></div>
      <div id="cwarn"></div>
      <div>
        <label class="lbl" for="pid">Mã sản phẩm (id): chữ thường, số, dấu gạch ngang</label>
        <input type="text" id="pid" autocomplete="off" spellcheck="false" aria-describedby="pid-msg">
        <div id="pid-msg" role="status"></div>
      </div>
    </section>`;
    host.querySelector("#cname").textContent = c.cand.name;
    c.warnings.forEach((w) => { const a = document.createElement("div"); a.className = "alert warn"; a.textContent = w; host.querySelector("#cwarn").append(a); });
    host.querySelector("#rechoose").addEventListener("click", () => { resetChoice(); drawCands(); drawChosen(); wiz.refresh(); });
    const pid = host.querySelector("#pid");
    pid.value = s1.id;
    const msg = host.querySelector("#pid-msg");
    const drawMsg = () => {
      const s = idState();
      msg.textContent = "";
      if (!s.valid) { const d = document.createElement("div"); d.className = "err"; d.textContent = "Mã chỉ gồm chữ thường a-z, số và dấu gạch ngang giữa các từ."; msg.append(d); }
      else if (s.exists) {
        const d = document.createElement("div"); d.className = "alert warn"; d.style.marginTop = "8px";
        d.textContent = s1.overwriteOk
          ? `Mã “${s1.id}” đã có. Bạn chọn ghi đè: file cũ sẽ được sao lưu (.bak) trước khi ghi.`
          : `Mã “${s1.id}” đã có sản phẩm. Ghi đè hay đổi mã khác?`;
        msg.append(d);
        if (!s1.overwriteOk) {
          const row = document.createElement("div"); row.className = "row wrap"; row.style.marginTop = "8px";
          const rn = document.createElement("button"); rn.type = "button"; rn.className = "btn-ghost"; rn.textContent = "Đổi mã khác";
          rn.addEventListener("click", () => { s1.id = uniqueId(s1.id, s1.existing); pid.value = s1.id; drawMsg(); pid.focus(); });
          const ow = document.createElement("button"); ow.type = "button"; ow.className = "btn-ghost"; ow.textContent = "Ghi đè (có sao lưu .bak)";
          ow.addEventListener("click", () => { s1.overwriteOk = true; drawMsg(); });
          row.append(rn, ow); msg.append(row);
        }
      }
      syncNext();
    };
    pid.addEventListener("input", () => { s1.id = pid.value.trim(); s1.idTouched = true; s1.overwriteOk = false; st.product = null; st.s2 = null; drawMsg(); });
    drawMsg();
    // ảnh xem trước
    const th = host.querySelector("#cthumbs");
    for (const rel of c.images.slice(0, 6)) {
      const r = await loadImage(ctx.api, rel);
      if (r && r.data_url && document.body.contains(th)) {
        const d = document.createElement("div"); d.className = "thumb";
        const img = document.createElement("img"); img.src = r.data_url; img.alt = "Ảnh sản phẩm";
        d.append(img); th.append(d);
      }
    }
    if (focus) pid.focus();
  }

  drawCands();
  drawChosen();
}
