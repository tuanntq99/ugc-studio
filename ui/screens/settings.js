import { esc } from "../esc.js";
import { fmtNum } from "../format.js";
import { ask } from "../lib/dialog.js";
import { h, copyText } from "../lib/dom.js";
import { authLine, keyInputError } from "../lib/claudefmt.js";
import { fmtBytes } from "../lib/modelfmt.js";
import { versionLabel, updateView } from "../lib/updatefmt.js";
import { versionBanner } from "../lib/uxfmt.js";

const PRE_STYLE = "margin:0;padding:12px;border-radius:12px;background:var(--code);max-height:220px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere";
const WARN_DEFAULT = "Thư mục model chưa nằm trong extra_model_paths.yaml của ComfyUI nên ComfyUI sẽ không thấy model. Thêm đoạn sau vào file đó rồi khởi động lại ComfyUI.";

const dirRow = (id, label, val) => `<div class="col" style="gap:4px"><label class="lbl" for="${id}">${label}</label>
  <div class="row" style="gap:8px;align-items:center"><input type="text" id="${id}" class="grow mono" style="min-width:0" value="${esc(val || "")}" placeholder="Để trống = mặc định" spellcheck="false" autocomplete="off"><button type="button" class="btn-ghost" data-pick="${id}">Chọn…</button></div></div>`;

export async function render(ctx, el) {
  const s = await ctx.api.get_settings();
  const cur = s && !s.error ? s : { theme: "Sáng", claude_timeout_s: 300 };
  const minutes = Math.round((cur.claude_timeout_s || 300) / 60);
  el.innerHTML = `<div class="page"><h1>Cài đặt</h1>
    <div id="msg"></div>
    <section class="card col" aria-labelledby="th-h"><h2 id="th-h">Giao diện</h2>
      <fieldset style="border:0;padding:0;margin:0"><legend class="lbl">Chế độ màu</legend>
      <div class="seg">${["Sáng", "Tối"].map((t) => `<label><input type="radio" name="theme" value="${t}"${cur.theme === t ? " checked" : ""}>${t}</label>`).join("")}</div></fieldset>
      <p class="faint">Áp dụng ngay và giữ cho lần mở sau.</p></section>
    <section class="card col" aria-labelledby="cl-h"><h2 id="cl-h">Claude</h2>
      <p class="muted" id="cl-state" aria-live="polite">Đang đọc...</p>
      <fieldset style="border:0;padding:0;margin:0"><legend class="lbl">Cách đăng nhập</legend>
      <div class="seg"><label><input type="radio" name="cmode" value="cli">Đăng nhập Claude CLI (máy của bạn)</label><label><input type="radio" name="cmode" value="api_key">API key (tính tiền vào key)</label></div></fieldset>
      <p class="faint">Đăng nhập CLI: chạy <code>claude auth login</code> trong cửa sổ dòng lệnh. Đưa app cho người khác thì mỗi người dùng API key của chính họ.</p>
      <div id="cl-keybox" class="col" style="gap:4px">
        <label class="lbl" for="cl-key">API key Anthropic</label>
        <div class="row" style="gap:8px;align-items:center"><input type="password" id="cl-key" class="grow mono" style="min-width:0" placeholder="sk-ant-…" spellcheck="false" autocomplete="off"><button type="button" class="btn" id="cl-save">Lưu key</button><button type="button" class="btn-ghost" id="cl-del">Xóa key</button></div>
        <p class="faint">Key được mã hóa trên máy này và chỉ gửi tới Anthropic.</p>
      </div>
      <div id="cl-msg"></div>
      <div style="max-width:320px"><label class="lbl" for="to">Giới hạn thời gian mỗi lần gọi (giây)</label><input type="number" id="to" min="10" max="3600" value="${esc(cur.claude_timeout_s)}"></div>
      <p class="faint">Hiện là ${fmtNum(minutes)} phút. Từ 10 đến 3.600 giây.</p></section>
    <section class="card col" aria-labelledby="fo-h"><h2 id="fo-h">Thư mục</h2>
      <p class="muted">Thư mục làm việc của video giữ nguyên. Ở đây chọn nơi để model và nơi xuất video hoàn chỉnh.</p>
      ${dirRow("md", "Thư mục model", cur.model_dir)}
      ${dirRow("ed", "Thư mục xuất video", cur.export_dir)}
      <p class="faint">Model nên ở ổ NVMe. Thư mục xuất đặt ở ổ còn nhiều chỗ (HDD được); nút “Xuất video” ở bước ⑤ chép file .mp4 và caption.txt sang đó.</p>
      <div class="row wrap" style="gap:8px"><button type="button" class="btn-ghost" id="dir-sug">Gợi ý theo máy</button><button type="button" class="btn" id="dir-save">Lưu</button></div>
      <div id="dir-msg" aria-live="polite"></div></section>
    <section class="card col" aria-labelledby="re-h"><h2 id="re-h">Tài nguyên</h2>
      <p class="muted">ComfyUI giữ model trong RAM (có thể hơn 20 GB). Khi rảnh, app tự dỡ model rồi tự tắt ComfyUI.</p>
      <div class="row wrap" style="gap:12px">
        <div style="max-width:200px"><label class="lbl" for="cf-free">Tự dỡ model sau (phút)</label><input type="number" id="cf-free" min="1" max="240" step="1" value="${esc(cur.comfy_free_min ?? 15)}"></div>
        <div style="max-width:200px"><label class="lbl" for="cf-kill">Tự tắt ComfyUI sau (phút)</label><input type="number" id="cf-kill" min="2" max="240" step="1" value="${esc(cur.comfy_kill_min ?? 20)}"></div>
      </div>
      <p class="faint">Số nguyên 1–240, tự tắt phải lớn hơn tự dỡ. Áp dụng từ lần ComfyUI bật sau.</p></section>
    <section class="card col" aria-labelledby="st-h" id="st-card"><h2 id="st-h">Dung lượng &amp; Sao lưu</h2>
      <div id="st-stats" class="row wrap" style="gap:8px"><span class="faint">Đang đo dung lượng...</span></div>
      <p id="st-bak" class="faint"></p>
      <div class="row wrap" style="gap:8px">
        <button type="button" class="btn-ghost" id="st-open">Mở thư mục dữ liệu</button>
        <button type="button" class="btn-ghost" id="st-clean" disabled>Dọn .bak cũ (&gt; 7 ngày)</button>
      </div></section>
    <section class="card col" aria-labelledby="ke-h"><h2 id="ke-h">Thông báo &amp; phím tắt</h2>
      <p class="muted">Ctrl+N video mới · Ctrl+S lưu · Ctrl+Enter bước tiếp · Esc đóng hộp thoại</p></section>
    <section class="card col" aria-labelledby="up-h"><h2 id="up-h">Phiên bản</h2>
      <p class="muted">Đang dùng <b id="up-cur">${esc(versionLabel(ctx.version && ctx.version.version) || "?")}</b>.</p>
      <div class="row wrap" style="gap:8px"><button type="button" class="btn-ghost" id="up-check">Kiểm tra cập nhật</button><button type="button" class="btn" id="up-install" hidden>Cập nhật ngay</button></div>
      <p id="up-msg" class="muted" aria-live="polite"></p>
      <p class="faint">Cập nhật tải bản mới từ trang phát hành của repo trên GitHub, kiểm mã SHA-256 rồi thay file exe và mở lại app. Dữ liệu, cài đặt và model giữ nguyên.</p></section>
    <section class="card col" aria-labelledby="ab-h"><h2 id="ab-h">Giới thiệu</h2>
      <p class="muted">UGC Studio (${esc(versionBanner(ctx.version && ctx.version.version) || "bản phát hành")}). Ghi công: LumReels (MIT), viet-nhu-nguoi (MIT), humanizer (MIT). Font Be Vietnam Pro và Nunito theo giấy phép SIL OFL. Giấy phép từng model xem ở màn Kiểm tra máy.</p></section>
  </div>`;
  const upMsg = el.querySelector("#up-msg"), upBtn = el.querySelector("#up-install"), upChk = el.querySelector("#up-check");
  const canUpdate = !!(ctx.version && ctx.version.can_update);
  upChk.addEventListener("click", async () => {
    upChk.disabled = true; upBtn.hidden = true; upMsg.className = "muted"; upMsg.textContent = "Đang hỏi GitHub...";
    try {
      const v = updateView(await ctx.api.update_check(), canUpdate);
      upMsg.className = v.error ? "err" : "muted"; upMsg.textContent = v.text; upBtn.hidden = !v.canInstall;
    } finally { upChk.disabled = false; }
  });
  upBtn.addEventListener("click", async () => {
    upBtn.disabled = upChk.disabled = true; upMsg.className = "muted";
    upMsg.textContent = "Đang tải và kiểm bản mới... App sẽ tự đóng rồi mở lại.";
    const r = await ctx.api.update_install();
    if (r && r.error) { upMsg.className = "err"; upMsg.textContent = r.error.message; upBtn.disabled = upChk.disabled = false; return; }
    upMsg.textContent = `Đã cài v${r.version}. Đang mở lại app...`;
  });
  const msg = el.querySelector("#msg");
  const show = (text) => { msg.innerHTML = text ? `<div class="alert" role="alert"></div>` : ""; if (text) msg.firstChild.textContent = text; };
  el.querySelectorAll('input[name="theme"]').forEach((r) => r.addEventListener("change", async () => {
    const prev = document.documentElement.getAttribute("data-theme");
    ctx.applyTheme(r.value);
    const res = await ctx.api.set_settings({ theme: r.value });
    if (res && res.error) {
      show(res.error.message);
      document.documentElement.setAttribute("data-theme", prev);
      el.querySelector(`input[name="theme"][value="${prev === "toi" ? "Tối" : "Sáng"}"]`).checked = true;
    } else show("");
  }));
  el.querySelector("#to").addEventListener("change", async (e) => {
    const res = await ctx.api.set_settings({ claude_timeout_s: Number(e.target.value) });
    show(res && res.error ? res.error.message : "");
    if (!(res && res.error)) ctx.toast("Đã lưu");
  });
  el.querySelectorAll("#cf-free, #cf-kill").forEach((inp) => inp.addEventListener("change", async () => {
    const res = await ctx.api.set_settings({ comfy_free_min: Number(el.querySelector("#cf-free").value),
                                             comfy_kill_min: Number(el.querySelector("#cf-kill").value) });
    show(res && res.error ? res.error.message : "");
    if (!(res && res.error)) ctx.toast("Đã lưu");
  }));

  // ---------- Thư mục ----------
  const md = el.querySelector("#md");
  const ed = el.querySelector("#ed");
  const dirMsg = el.querySelector("#dir-msg");
  const dirBtns = () => el.querySelectorAll("#dir-sug, #dir-save, [data-pick]");
  let busy = false;

  const call = async (name, ...args) => {
    const fn = ctx.api && ctx.api[name];
    if (typeof fn !== "function") return { error: { message: "Bản này chưa hỗ trợ chức năng này." } };
    try { return await fn(...args); }
    catch (e) { return { error: { message: String((e && e.message) || e) } }; }
  };

  const withBusy = async (work) => {
    if (busy) return;
    busy = true;
    dirBtns().forEach((b) => { b.disabled = true; });
    try { await work(); }
    finally {
      busy = false;
      if (el.isConnected) dirBtns().forEach((b) => { b.disabled = false; });
    }
  };

  const showDir = (res, okText) => {
    dirMsg.textContent = "";
    if (!res) return;
    if (res.error) {
      dirMsg.append(h("div", { class: "alert", role: "alert" }, res.error.message || "Không lưu được."));
      return;
    }
    if (res.warn) {
      const text = typeof res.warn === "string" ? res.warn : (res.warn.message || WARN_DEFAULT);
      const box = h("div", { class: "alert warn", role: "alert" }, h("p", { style: "margin:0" }, text));
      if (res.yaml_snippet) {
        const pre = h("pre", { class: "mono", style: PRE_STYLE }, res.yaml_snippet);
        const cp = h("button", {
          type: "button", class: "btn-ghost btn-sm",
          onclick: async () => {
            const ok = await copyText(res.yaml_snippet, pre);
            ctx.toast(ok ? "Đã chép đoạn YAML" : "Không chép được — chữ đã chọn sẵn, bấm Ctrl+C");
          },
        }, "Chép");
        box.append(h("div", { class: "col", style: "gap:6px;margin-top:8px" }, pre, h("div", { class: "row" }, cp)));
      }
      dirMsg.append(box);
      return;
    }
    if (okText) dirMsg.append(h("p", { class: "faint", style: "margin:0" }, okText));
  };

  el.querySelectorAll("[data-pick]").forEach((b) => b.addEventListener("click", () => withBusy(async () => {
    const r = await call("pick_folder");
    if (!el.isConnected) return;
    if (r && r.error) { showDir(r); return; }
    if (r && r.path) {
      const input = el.querySelector("#" + b.dataset.pick);
      input.value = r.path;
      showDir({}, "Đã chọn — bấm Lưu để áp dụng.");
    }
  })));

  el.querySelector("#dir-sug").addEventListener("click", () => withBusy(async () => {
    const r = await call("suggest_dirs");
    if (!el.isConnected) return;
    if (r && r.error) { showDir(r); return; }
    if (r && r.model_dir) md.value = r.model_dir;
    if (r && r.export_dir) ed.value = r.export_dir;
    showDir({}, (r && (r.model_dir || r.export_dir))
      ? "Đã điền gợi ý theo máy — kiểm lại rồi bấm Lưu."
      : "Không đưa ra được gợi ý cho máy này.");
  }));

  el.querySelector("#dir-save").addEventListener("click", () => withBusy(async () => {
    const val = (input) => input.value.trim() || null;
    const r = await call("set_settings", { model_dir: val(md), export_dir: val(ed) });
    if (!el.isConnected) return;
    showDir(r || {}, "");
    if (!(r && r.error)) ctx.toast("Đã lưu");
  }));

  // ---------- Claude: chế độ đăng nhập (Đợt 5) ----------
  const clState = el.querySelector("#cl-state"), clMsg = el.querySelector("#cl-msg"), clKey = el.querySelector("#cl-key");
  const clKeyBox = el.querySelector("#cl-keybox");
  const clSave = el.querySelector("#cl-save"), clDel = el.querySelector("#cl-del");
  const clRadios = () => el.querySelectorAll('input[name="cmode"]');
  const clErr = (text) => { clMsg.textContent = ""; if (text) clMsg.append(h("div", { class: "alert", role: "alert" }, text)); };
  const clNote = (text) => { clMsg.textContent = ""; if (text) clMsg.append(h("p", { class: "faint", role: "status", style: "margin:0" }, text)); };
  let auth = null, clBusy = true, pendingKeyMode = false;
  const drawAuth = () => {
    clState.textContent = auth ? authLine(auth) : "Đang đọc...";
    const mode = auth && !auth.error ? auth.mode : "cli";
    const showMode = pendingKeyMode && mode === "cli" ? "api_key" : mode;
    clRadios().forEach((r) => { r.checked = r.value === showMode; r.disabled = clBusy; });
    clKeyBox.hidden = showMode !== "api_key";
    clSave.disabled = clBusy;
    clDel.disabled = clBusy || !(auth && auth.has_key);
  };
  const loadAuth = async () => { auth = await call("claude_auth"); };
  const clWork = async (work) => {
    if (clBusy) return;
    clBusy = true; drawAuth();
    try { await work(); await loadAuth(); }
    finally { clBusy = false; if (el.isConnected) drawAuth(); }
  };

  clRadios().forEach((r) => r.addEventListener("change", () => {
    if (r.value === "api_key" && !(auth && auth.has_key)) {
      pendingKeyMode = true;
      clErr("Nhập API key rồi bấm Lưu key để chuyển sang chế độ này.");
      drawAuth();
      clKey.focus();
      return;
    }
    pendingKeyMode = false;
    clWork(async () => {
      clErr("");
      const res = await call("set_settings", { claude_mode: r.value });
      if (!el.isConnected) return;
      if (res && res.error) clErr(res.error.message); else ctx.toast("Đã lưu");
    });
  }));

  const saveKey = () => {
    if (clBusy) return;
    const bad = keyInputError(clKey.value);
    if (bad) { clErr(bad); clKey.focus(); return; }
    clWork(async () => {
      clErr("");
      clSave.textContent = "Đang kiểm…";
      try {
        const res = await call("claude_key_set", clKey.value);
        if (!el.isConnected) return;
        if (res && res.error) clErr(res.error.message);
        else { clKey.value = ""; ctx.toast("Đã lưu API key"); }
      } finally { clSave.textContent = "Lưu key"; }
    });
  };
  clSave.addEventListener("click", saveKey);
  clKey.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); saveKey(); } });

  let delArm = null;
  clDel.addEventListener("click", () => {
    if (clBusy) return;
    if (!delArm) {
      clDel.textContent = "Bấm lần nữa để xóa";
      clNote("Bấm Xóa key lần nữa trong 4 giây để xóa hẳn key khỏi máy.");
      delArm = setTimeout(() => { delArm = null; if (el.isConnected) { clDel.textContent = "Xóa key"; clNote(""); } }, 4000);
      return;
    }
    clearTimeout(delArm); delArm = null; clDel.textContent = "Xóa key";
    clWork(async () => {
      const res = await call("claude_key_clear");
      if (!el.isConnected) return;
      if (res && res.error) clErr(res.error.message); else { clNote(""); ctx.toast("Đã xóa API key, quay về đăng nhập CLI"); }
    });
  });

  drawAuth();
  await loadAuth();
  clBusy = false;
  if (el.isConnected) drawAuth();

  // ---------- Dung lượng & Sao lưu ----------
  const stStats = el.querySelector("#st-stats"), stBak = el.querySelector("#st-bak");
  const stClean = el.querySelector("#st-clean"), stOpen = el.querySelector("#st-open");
  let lastSummary = null;
  async function loadStorage() {
    if (!ctx.api || typeof ctx.api.storage_summary !== "function") {
      stStats.innerHTML = `<span class="faint">Bản này chưa hỗ trợ thống kê dung lượng.</span>`;
      return;
    }
    const r = await call("storage_summary", 7);
    if (!el.isConnected) return;
    if (r && r.error) { stStats.innerHTML = `<span class="err">${esc(r.error.message)}</span>`; return; }
    lastSummary = r;
    const b = r.buckets || {};
    stStats.innerHTML = [
      ["Video", b.videos?.bytes || 0],
      ["Nhân vật", b.chars?.bytes || 0],
      ["Sản phẩm", b.products?.bytes || 0],
      ["Tạm (tmp)", b.tmp?.bytes || 0],
    ].map(([lbl, sz]) => `<span class="chip">${lbl}: ${esc(fmtBytes(sz))}</span>`).join("");
    stBak.textContent = r.old_bak_count
      ? `Tổng cộng ${r.bak_count} file .bak (${fmtBytes(r.bak_bytes)}), trong đó ${r.old_bak_count} file cũ > 7 ngày (${fmtBytes(r.old_bak_bytes)}).`
      : `Hiện có ${r.bak_count} file .bak (${fmtBytes(r.bak_bytes)}), chưa có file nào cũ hơn 7 ngày.`;
    stClean.disabled = !r.old_bak_count;
  }
  stOpen.addEventListener("click", () => call("open_data_root"));
  stClean.addEventListener("click", async () => {
    if (!lastSummary || !lastSummary.old_bak_count) return;
    const ok = await ask(ctx, {
      title: `Xóa ${lastSummary.old_bak_count} file sao lưu .bak cũ?`,
      lines: [`Giải phóng khoảng ${fmtBytes(lastSummary.old_bak_bytes)}. Chỉ xóa các bản sao lưu quá 7 ngày, không chạm file chính.`],
      files: lastSummary.old_bak_files || [],
      ok: "Xóa .bak cũ",
      cancel: "Giữ lại",
    });
    if (!ok) return;
    const r = await call("cleanup_old_backups", 7);
    if (r && r.error) { show(r.error.message); return; }
    ctx.toast(`Đã dọn ${(r.removed || []).length} file .bak cũ (${fmtBytes(r.freed_bytes || 0)}).`);
    await loadStorage();
  });
  await loadStorage();
}
