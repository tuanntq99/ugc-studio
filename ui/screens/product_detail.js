import { ico } from "../icons.js";
import { fmtNum } from "../format.js";
import { boxSize, defaultBox, sizeWarning } from "../lib/box.js";
import { createBoxEditor, BOX_COLORS } from "../lib/boxeditor.js";
import { chipEditor } from "../lib/chipeditor.js";
import { ask } from "../lib/dialog.js";
import { h } from "../lib/dom.js";
import { isSkuKey } from "../lib/ids.js";
import { clearImageCache, loadImage } from "../lib/img.js";
import { bgStatusText, bgToggleLabel, brandOcrNote, buildProductPatch } from "../lib/productfmt.js";

export async function render(ctx, el, pid) {
  const res = await ctx.api.get_product(pid);
  if (!el.isConnected) return;
  if (!res || res.error) {
    el.innerHTML = `<div class="page"><h1>Không mở được sản phẩm</h1><div class="alert" role="alert"></div><a class="btn-ghost" href="#products">← Danh sách sản phẩm</a></div>`;
    el.querySelector(".alert").textContent = (res && res.error && res.error.message) || "Không tìm thấy sản phẩm.";
    return;
  }

  let prod = res.product;
  let meta = res.sku_meta || {};

  const edits = {
    name: prod.name || "",
    category: prod.category || "",
    can_stand: prod.can_stand !== false,
    facts: [...((prod.facts && prod.facts.items) || [])],
    banned: [...(prod.banned_phrases || [])],
    promo: [...((prod.promo && prod.promo.items) || [])],
    rules: [...(prod.rules || [])],
    disclaimer: prod.disclaimer || "",
    skus: {},
  };
  for (const [k, s] of Object.entries(prod.skus || {})) {
    edits.skus[k] = { noun: (s && s.noun) || "", brand_ocr: (s && s.brand_ocr) || "" };
  }

  el.innerHTML = `<div class="page">
    <div class="crumbs"><a href="#products">Sản phẩm</a><span>/</span><span id="crumb-name"></span></div>
    <div class="row wrap">
      <h1 class="grow" id="pd-title" style="overflow-wrap:anywhere"></h1>
      <a class="btn-ghost" href="#products">← Danh sách</a>
      <button type="button" class="btn" id="pd-video">${ico("video", 16)} Tạo video mới</button>
    </div>
    <div class="wiz-body" style="align-items:start">
      <section class="col" id="pd-skus" aria-label="Ảnh SKU đã cắt"></section>
      <section class="card col" id="pd-info" aria-label="Thông tin và quy tắc sản phẩm"></section>
    </div>
  </div>`;

  const $ = (id) => el.querySelector("#" + id);
  const syncTitle = () => {
    $("crumb-name").textContent = edits.name || pid;
    $("pd-title").textContent = edits.name || pid;
  };
  syncTitle();

  $("pd-video").addEventListener("click", () => {
    ctx.resetWizard({ product: pid, step1Done: true });
    ctx.go("#new/3a");
  });

  async function reloadProduct() {
    const fresh = await ctx.api.get_product(pid);
    if (!fresh || fresh.error) return;
    prod = fresh.product;
    meta = fresh.sku_meta || {};
    for (const k of Object.keys(prod.skus || {})) {
      if (!edits.skus[k]) {
        const s = prod.skus[k] || {};
        edits.skus[k] = { noun: s.noun || "", brand_ocr: s.brand_ocr || "" };
      }
    }
    for (const k of Object.keys(edits.skus)) {
      if (!(prod.skus || {})[k]) delete edits.skus[k];
    }
    drawSkus();
  }

  async function openCropDialog({ skuKey, isNew }) {
    const picked = await ctx.api.pick_images();
    if (!picked || picked.error) {
      if (picked && picked.error) ctx.toast(picked.error.message);
      return;
    }
    const imgs = picked.images || [];
    if (!imgs.length) return;
    const staged = await ctx.api.stage_picked(imgs[0].token);
    if (!staged || staged.error) {
      ctx.toast((staged && staged.error && staged.error.message) || "Không nạp được ảnh.");
      return;
    }
    const imgData = await loadImage(ctx.api, staged.image, "tmp");
    if (!imgData || imgData.error) {
      ctx.toast((imgData && imgData.error && imgData.error.message) || "Không mở được ảnh.");
      return;
    }

    let box = defaultBox(imgData.w, imgData.h);
    const keyInp = isNew
      ? h("input", { type: "text", id: "dlg-sku-key", autocomplete: "off", spellcheck: "false", placeholder: "vd: may_say, hop_phu" })
      : null;
    const cleanChk = h("input", { type: "checkbox", id: "dlg-clean-bg", checked: true });
    const sizeLbl = h("p", { class: "mono muted", style: "margin:0" });
    const warnHost = h("div", {});
    const editorHost = h("div", {});
    const errEl = h("div", { class: "err", role: "alert" });
    const okBtn = h("button", { type: "button", class: "btn" }, "Cắt & lưu SKU");
    const cancelBtn = h("button", { type: "button", class: "btn-ghost" }, "Hủy");

    const refreshBoxInfo = () => {
      const [bw, bh] = boxSize(box);
      sizeLbl.textContent = `Vùng cắt: ${fmtNum(bw)} × ${fmtNum(bh)} px`;
      warnHost.textContent = "";
      const wn = sizeWarning(box);
      if (wn) warnHost.append(h("div", { class: "alert warn" }, wn));
    };

    const dlg = h("div", { role: "dialog", "aria-labelledby": "crop-h", class: "card col", style: "max-width:760px;width:calc(100% - 32px);max-height:92vh;overflow:auto" },
      h("h2", { id: "crop-h" }, isNew ? "Thêm SKU từ ảnh" : `Cắt lại ảnh SKU: ${skuKey}`),
      isNew ? h("div", {}, h("label", { class: "lbl", htmlFor: "dlg-sku-key" }, "Mã SKU (chữ thường, số, - hoặc _)"), keyInp) : null,
      editorHost,
      sizeLbl,
      warnHost,
      h("label", { class: "row", style: "gap:8px;align-items:center;cursor:pointer" }, cleanChk, h("span", {}, "Tự tách nền đồng màu sang trắng")),
      errEl,
      h("div", { class: "row wrap", style: "justify-content:flex-end;gap:8px" }, cancelBtn, okBtn),
    );
    ctx.dialog("");
    const dim = document.querySelector("#overlay .dim");
    dim.textContent = "";
    dim.append(dlg);

    const ed = createBoxEditor(editorHost, {
      url: imgData.data_url, w: imgData.w, h: imgData.h, alt: "Ảnh để cắt SKU",
      onChange: (_id, nb) => { box = nb; refreshBoxInfo(); },
    });
    ed.setBoxes([{ id: 1, box, color: BOX_COLORS[0], label: skuKey || "sku" }]);
    refreshBoxInfo();

    cancelBtn.addEventListener("click", () => ctx.closeDialog());
    okBtn.addEventListener("click", async () => {
      errEl.textContent = "";
      const finalSku = isNew ? keyInp.value.trim() : skuKey;
      if (!isSkuKey(finalSku)) {
        errEl.textContent = "Mã SKU chỉ gồm chữ thường không dấu, số, - hoặc _.";
        if (keyInp) keyInp.focus();
        return;
      }
      if (isNew && (prod.skus || {})[finalSku]) {
        errEl.textContent = `SKU "${finalSku}" đã tồn tại.`;
        keyInp.focus();
        return;
      }
      okBtn.disabled = true;
      const r = await ctx.api.recrop_sku(pid, finalSku, staged.image, box, "tmp", cleanChk.checked);
      okBtn.disabled = false;
      if (!r || r.error) {
        errEl.textContent = (r && r.error && r.error.message) || "Không lưu được SKU.";
        return;
      }
      clearImageCache();
      ctx.closeDialog();
      ctx.toast(`Đã lưu ảnh SKU ${finalSku}`);
      await reloadProduct();
    });
  }

  function drawSkus() {
    const host = $("pd-skus");
    host.textContent = "";
    const entries = Object.entries(prod.skus || {});
    const card = h("div", { class: "card col" },
      h("div", { class: "row wrap" },
        h("h2", { class: "grow" }, `Ảnh SKU (${entries.length})`),
        h("button", { type: "button", class: "btn-ghost btn-sm", id: "add-sku", onclick: () => openCropDialog({ skuKey: "", isNew: true }) }, "+ Thêm SKU từ ảnh")),
      h("p", { class: "faint", style: "margin-top:-6px" }, "Kiểm tra ảnh cắt và ảnh vuông ghép bối cảnh trước khi tạo video."));

    for (const [key, s] of entries) {
      const m = meta[key] || {};
      const se = edits.skus[key] || (edits.skus[key] = { noun: (s && s.noun) || "", brand_ocr: (s && s.brand_ocr) || "" });
      const cleaned = !!m.bg_cleaned;

      const refBox = h("div", { class: "slot sq faint", style: "width:110px;height:110px;overflow:hidden;font-size:12px" }, "Chưa có");
      const compBox = h("div", { class: "slot sq faint", style: "width:110px;height:110px;overflow:hidden;font-size:12px" }, "Chưa có 1×1");
      const paint = (box, rel) => {
        if (!rel) return;
        loadImage(ctx.api, rel, "data").then((im) => {
          if (!box.isConnected || !im || !im.data_url) return;
          box.textContent = "";
          box.append(h("img", { src: im.data_url, alt: `Ảnh ${key}`, style: "width:100%;height:100%;object-fit:contain;display:block" }));
        });
      };
      paint(refBox, s && s.ref);
      paint(compBox, s && s.compose_ref);

      const nounIn = h("input", { type: "text", id: `sku-noun-${key}`, value: se.noun, autocomplete: "off", placeholder: "bottle, hair dryer..." });
      nounIn.addEventListener("input", () => { se.noun = nounIn.value; });
      const ocrIn = h("input", { type: "text", id: `sku-ocr-${key}`, value: se.brand_ocr, autocomplete: "off", placeholder: "Để trống nếu không có chữ nhãn" });
      const ocrNote = h("p", { class: "faint", style: "margin:4px 0 0" }, brandOcrNote(se.brand_ocr));
      ocrIn.addEventListener("input", () => {
        se.brand_ocr = ocrIn.value;
        ocrNote.textContent = brandOcrNote(se.brand_ocr);
      });

      const bgBtn = h("button", { type: "button", class: "btn-sm btn-ghost" }, bgToggleLabel(cleaned));
      bgBtn.addEventListener("click", async () => {
        bgBtn.disabled = true;
        const r = await ctx.api.toggle_sku_bg(pid, key, !cleaned);
        bgBtn.disabled = false;
        if (!r || r.error) { ctx.toast((r && r.error && r.error.message) || "Không đổi được nền ảnh."); return; }
        clearImageCache();
        ctx.toast(r.cleaned ? "Đã tách nền trắng" : "Đã khôi phục ảnh gốc");
        await reloadProduct();
      });

      const cropBtn = h("button", { type: "button", class: "btn-sm btn-ghost" }, "Chọn ảnh & cắt lại");
      cropBtn.addEventListener("click", () => openCropDialog({ skuKey: key, isNew: false }));

      const delBtn = h("button", { type: "button", class: "btn-sm btn-ghost", disabled: entries.length <= 1 }, "Xóa SKU");
      delBtn.addEventListener("click", async () => {
        const ok = await ask(ctx, {
          title: `Xóa SKU “${key}”?`,
          lines: ["SKU này sẽ bị bỏ khỏi hồ sơ sản phẩm (file cũ vẫn giữ sao lưu trong product.json.bak)."],
          ok: "Xóa SKU", cancel: "Giữ lại",
        });
        if (!ok) return;
        const r = await ctx.api.delete_sku(pid, key);
        if (!r || r.error) { ctx.toast((r && r.error && r.error.message) || "Không xóa được SKU."); return; }
        ctx.toast(`Đã xóa SKU ${key}`);
        await reloadProduct();
      });

      const row = h("article", { class: "card flat col", style: "gap:10px" },
        h("div", { class: "row wrap" },
          h("b", { class: "mono grow" }, key),
          h("span", { class: `chip ${cleaned ? "ok" : ""}` }, bgStatusText(cleaned, m.has_raw))),
        h("div", { class: "row wrap", style: "gap:12px" },
          h("div", { class: "col", style: "gap:4px" }, refBox, h("span", { class: "faint", style: "text-align:center" }, "Ảnh cắt")),
          h("div", { class: "col", style: "gap:4px" }, compBox, h("span", { class: "faint", style: "text-align:center" }, "Vuông 1×1"))),
        h("div", { class: "grid", style: "grid-template-columns:1fr 1fr;gap:10px" },
          h("div", {}, h("label", { class: "lbl", htmlFor: `sku-noun-${key}` }, "Tên gọi tiếng Anh (noun)"), nounIn),
          h("div", {}, h("label", { class: "lbl", htmlFor: `sku-ocr-${key}` }, "Chữ nhãn (brand_ocr)"), ocrIn)),
        ocrNote,
        h("div", { class: "row wrap", style: "gap:8px" }, bgBtn, cropBtn, delBtn));
      card.append(row);
    }
    host.append(card);
    drawBroll(host);
  }

  function drawBroll(host) {
    const list = (res && res.broll_list) || [];
    const card = h("div", { class: "card col", style: "gap:12px" });
    const addBtn = h("button", { type: "button", class: "btn-ghost", id: "pd-add-broll" }, "+ Thêm clip B-roll (.mp4)");
    addBtn.addEventListener("click", async () => {
      const picked = await ctx.api.pick_video_file();
      if (!picked || picked.error) { if (picked && picked.error) ctx.toast(picked.error.message); return; }
      if (!picked.token) return;
      addBtn.disabled = true;
      try {
        const added = await ctx.api.add_product_broll(pid, picked.token, null, picked.name || "");
        if (!added || added.error) { ctx.toast((added && added.error && added.error.message) || "Không thêm được clip."); return; }
        res.broll_list = [...((res && res.broll_list) || []), added.item];
        ctx.toast(`Đã thêm clip B-roll: ${added.item.slug}`);
        drawSkus();
      } finally { addBtn.disabled = false; }
    });

    card.append(
      h("div", { class: "row wrap", style: "justify-content:space-between;align-items:center" },
        h("h2", {}, `Clip B-roll cận sản phẩm (${list.length})`), addBtn),
      h("p", { class: "faint" }, "Không cần quay người thật — dùng clip sản phẩm quay sẵn/hãng (tự tắt âm gốc). Nếu chưa có clip, Bước ③b/⑤ tự dùng ảnh SKU 1080p chuyển động.")
    );
    if (!list.length) {
      card.append(h("p", { class: "muted" }, "Chưa có clip B-roll. Bạn vẫn tạo được B-roll sắc nét từ ảnh SKU ở trên."));
    }
    for (const item of list) {
      const del = h("button", {
        type: "button", class: "btn-ghost btn-sm",
        onclick: async () => {
          const r = await ctx.api.delete_product_broll(pid, item.slug);
          if (r && r.error) { ctx.toast(r.error.message); return; }
          res.broll_list = list.filter((x) => x.slug !== item.slug);
          ctx.toast(`Đã xóa B-roll ${item.slug}`);
          drawSkus();
        },
      }, "Xóa");
      const metaChips = h("div", { class: "row wrap", style: "gap:6px" },
        h("span", { class: "chip ok" }, `${item.dur || 0}s`),
        item.w && item.h ? h("span", { class: "chip" }, `${item.w}×${item.h}`) : null);
      const vidBox = item.url
        ? h("div", { class: "player-frame", style: "width:96px" },
          h("video", { src: item.url, controls: true, muted: true, playsinline: true, preload: "metadata" }))
        : h("div", { class: "slot tall", style: "width:96px" }, "B-roll");
      card.append(h("article", { class: "card flat row wrap", style: "gap:12px;align-items:center" },
        vidBox,
        h("div", { class: "col grow", style: "gap:6px" },
          h("b", {}, item.label || item.slug),
          h("span", { class: "mono faint" }, item.slug),
          metaChips),
        del));
    }
    host.append(card);
  }

  function drawInfo() {
    const info = $("pd-info");
    info.textContent = "";
    const nameIn = h("input", { type: "text", id: "pd-name", value: edits.name });
    nameIn.addEventListener("input", () => { edits.name = nameIn.value; syncTitle(); });
    const catIn = h("input", { type: "text", id: "pd-cat", value: edits.category });
    catIn.addEventListener("input", () => { edits.category = catIn.value; });
    const standChk = h("input", { type: "checkbox", id: "pd-stand", checked: edits.can_stand });
    standChk.addEventListener("change", () => { edits.can_stand = standChk.checked; });
    const disIn = h("textarea", { id: "pd-dis", rows: 3, value: edits.disclaimer });
    disIn.addEventListener("input", () => { edits.disclaimer = disIn.value; });

    const cFacts = h("div", {});
    const cBan = h("div", {});
    const cPromo = h("div", {});
    const cRules = h("div", {});
    const errEl = h("div", { class: "err", role: "alert" });
    const dirtyChip = h("span", { class: "chip warn", hidden: true }, "Chưa lưu");
    const markDirty = () => { dirtyChip.hidden = false; };
    const saveBtn = h("button", { type: "button", class: "btn", id: "pd-save" }, "Lưu thay đổi");

    info.append(
      h("h2", {}, "Thông tin & quy tắc"),
      h("div", {}, h("label", { class: "lbl", htmlFor: "pd-name" }, "Tên sản phẩm"), nameIn),
      h("div", {}, h("label", { class: "lbl", htmlFor: "pd-cat" }, "Ngành"), catIn),
      h("div", { class: "card flat col", style: "gap:6px" },
        h("label", { class: "row", style: "gap:8px;align-items:center;cursor:pointer" }, standChk,
          h("b", {}, "Sản phẩm tự đứng được trên mặt bàn")),
        h("span", { class: "faint" }, "Bỏ tích với sản phẩm không tự đứng được (máy sấy, dây cáp…) để app không gợi ý tư thế đặt lên bàn.")),
      cFacts,
      cBan,
      cPromo,
      cRules,
      h("div", {}, h("label", { class: "lbl", htmlFor: "pd-dis" }, "Disclaimer (tùy chọn — ghi vào caption.txt)"), disIn),
      errEl,
      h("div", { class: "row wrap sticky-save", style: "gap:10px;align-items:center" }, saveBtn, dirtyChip, h("span", { class: "faint grow" }, "Ctrl+S để lưu nhanh")));

    [nameIn, catIn, disIn].forEach((inp) => inp.addEventListener("input", markDirty));
    standChk.addEventListener("change", markDirty);
    chipEditor(cFacts, { id: "pd-facts", label: "Facts (thông tin thật trên nhãn / hãng)", items: edits.facts, onChange: (l) => { edits.facts = l; markDirty(); } });
    chipEditor(cBan, { id: "pd-ban", label: "Cụm cấm trong lời thoại", items: edits.banned, tone: "bad", onChange: (l) => { edits.banned = l; markDirty(); } });
    chipEditor(cPromo, { id: "pd-promo", label: "Khuyến mãi", items: edits.promo, tone: "warn", onChange: (l) => { edits.promo = l; markDirty(); } });
    chipEditor(cRules, { id: "pd-rules", label: "Quy tắc viết lời", items: edits.rules, onChange: (l) => { edits.rules = l; markDirty(); } });

    let saving = false;
    const doSave = async () => {
      if (saving) return;
      errEl.textContent = "";
      const patch = buildProductPatch(edits);
      if (!patch.name) { errEl.textContent = "Tên sản phẩm không được để trống."; nameIn.focus(); return; }
      saving = true;
      saveBtn.disabled = true;
      try {
        const r = await ctx.api.update_product(pid, patch);
        if (!r || r.error) { errEl.textContent = (r && r.error && r.error.message) || "Không lưu được."; return; }
        prod = r.product;
        dirtyChip.hidden = true;
        ctx.toast("Đã lưu thay đổi sản phẩm");
      } finally { saving = false; saveBtn.disabled = false; }
    };
    saveBtn.addEventListener("click", doSave);
    const onSave = () => { if (document.body.contains(el)) doSave(); else document.removeEventListener("ugc:save", onSave); };
    document.addEventListener("ugc:save", onSave);
  }

  drawSkus();
  drawInfo();
}
