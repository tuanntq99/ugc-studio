import { esc } from "./esc.js";
import { ico } from "./icons.js";
import { canEnter, nextStep, parseHash, stepDone, themeAttr, STEPS } from "./router.js";
import { poll as pollJob } from "./poll.js";
import * as home from "./screens/home.js";
import * as products from "./screens/products.js";
import * as productDetail from "./screens/product_detail.js";
import * as videos from "./screens/videos.js";
import * as library from "./screens/library.js";
import * as settings from "./screens/settings.js";
import * as doctor from "./screens/doctor.js";
import * as chars from "./screens/chars.js";
import * as setup from "./screens/setup.js";
import { bodies } from "./screens/wizard_bodies.js";
import { lightView, hintLine } from "./lib/comfyfmt.js";
import { ask } from "./lib/dialog.js";
import { versionBanner, draftBadge } from "./lib/uxfmt.js";

export { esc };

const STEP_NAMES = { "1": "Sản phẩm", "2": "Asset + thông tin", "3a": "Hướng kể", "3b": "Storyboard", "4": "Ghép ảnh", "5": "Render" };
const WIZ_STEPS = [["1", "Sản phẩm"], ["2", "Asset + thông tin"], ["3", "Hướng kể"], ["4", "Ghép ảnh"], ["5", "Render"]];

const root = document.getElementById("root");
const overlay = document.getElementById("overlay");

/** Trạng thái phiên wizard (bộ nhớ, không ghi đĩa). video: mở lại từ danh sách; kf: ④ đã đủ keyframe; render: ⑤ đã xong. */
export const state = { product: null, step1Done: false, angle: null, draftAt: null, s1: null, s2: null, s3: null, sb: null, video: null, kf: null, render: null };

function offlineApi() {
  const err = { error: { kind: "no_bridge", message: "Không kết nối được với phần Python của ứng dụng." } };
  return new Proxy({}, { get: () => async () => err });
}

async function getApi() {
  if (window.pywebview && window.pywebview.api) return window.pywebview.api;
  return new Promise((resolve) => {
    window.addEventListener("pywebviewready", () => resolve(window.pywebview.api), { once: true });
    setTimeout(() => resolve(window.pywebview && window.pywebview.api ? window.pywebview.api : offlineApi()), 3000);
  });
}

export const ctx = {
  api: null,
  state,
  esc,
  go(hash) { location.hash = hash; },
  poll(jobId, opts) { return pollJob(ctx.api, jobId, opts); },
  applyTheme(theme) { document.documentElement.setAttribute("data-theme", themeAttr(theme)); },
  markSaved() { state.draftAt = new Date(); const s = document.getElementById("draft-wrap"); if (s) s.innerHTML = draftHtml(); },
  resetWizard(patch = {}) {
    if ((state.s1 || state.s2) && ctx.api) ctx.api.close_session();
    Object.assign(state, { product: null, step1Done: false, angle: null, draftAt: null, s1: null, s2: null, s3: null, sb: null, video: null, kf: null, render: null }, patch);
  },
  /** Mã video đang làm: mở từ danh sách (state.video) hay vừa lưu ở ③ (state.sb.savedVid). */
  currentVid() { return state.video?.id || state.sb?.savedVid || null; },
  /** Thông báo góc phải: xếp cột trong #toasts (không đè nhau), giữ tối đa 3. */
  toast(msg) {
    let box = document.getElementById("toasts");
    if (!box) {
      box = document.createElement("div");
      box.id = "toasts";
      box.className = "toasts";
      document.body.appendChild(box);
    }
    const t = document.createElement("div");
    t.className = "toast";
    t.setAttribute("role", "status");
    t.textContent = msg;
    box.appendChild(t);
    while (box.children.length > 3) box.firstElementChild.remove();
    setTimeout(() => t.remove(), 3000);
  },
  doctorBadge: 0,
};

function draftHtml() {
  const b = draftBadge(state.draftAt);
  return `${b.saved ? ico("check", 14) : ""}<span id="draft">${esc(b.text)}</span>`;
}

function nav(route, cur, icon, label, extra = "") {
  const c = cur === route ? ' aria-current="page"' : "";
  return `<a class="nav" href="#${route}" title="${esc(label)}"${c}>${ico(icon)}<span class="grow">${label}</span>${extra}</a>`;
}

function shell(route) {
  const badge = ctx.doctorBadge ? `<span class="chip warn badge" aria-label="${ctx.doctorBadge} mục cần xử lý">${ctx.doctorBadge}</span>` : "";
  const cur = route === "new" ? "videos" : route;
  root.innerHTML = `
  <nav class="side" aria-label="Chính">
    <a class="logo" href="#home" title="UGC Studio"><i aria-hidden="true">U</i><span class="brand-txt">UGC Studio</span></a>
    ${nav("home", cur, "home", "Trang chủ")}
    ${nav("products", cur, "box", "Sản phẩm")}
    ${nav("videos", cur, "video", "Video")}
    ${nav("library", cur, "book", "Kho Kịch Bản &amp; Action")}
    ${nav("chars", cur, "user", "Nhân vật &amp; Giọng")}
    <div class="spacer"></div>
    <button type="button" class="nav comfy" id="comfy-light" aria-haspopup="dialog">${lightHtml()}</button>
    ${nav("doctor", cur, "chip", "Kiểm tra máy", badge).replace('class="nav"', 'class="nav doctor"')}
    ${nav("settings", cur, "gear", "Cài đặt")}
    ${ctx.version ? `<p class="faint" id="app-ver" style="margin:0;padding:0 12px">${esc(versionBanner(ctx.version.version))}</p>` : ""}
  </nav>
  <main class="main" id="main" tabindex="-1"></main>`;
  document.getElementById("comfy-light").addEventListener("click", openComfy);
  return document.getElementById("main");
}

// ---- Đèn ComfyUI: hỏi 10 s, bỏ qua khi cửa sổ ẩn ----
ctx.comfy = null;
function lightHtml() {
  const v = lightView(ctx.comfy);
  return `<span class="cdot ${v.tone}" aria-hidden="true"></span><span class="grow">${esc(v.text)}</span>`;
}
function paintLight() { const b = document.getElementById("comfy-light"); if (b) b.innerHTML = lightHtml(); }
async function refreshComfy() {
  if (document.hidden || !ctx.api) return;
  try { ctx.comfy = await ctx.api.comfy_status(); } catch (_) { ctx.comfy = null; }
  paintLight();
}
async function openComfy() {
  await refreshComfy();
  const st = ctx.comfy, v = lightView(st), hint = hintLine(st);
  const dis = (ok) => (ok ? "" : ` disabled${v.reason ? ` title="${esc(v.reason)}"` : ""}`);
  const ov = ctx.dialog(`<div role="dialog" aria-labelledby="cf-h" class="card col" style="max-width:440px;width:calc(100% - 48px)">
    <h2 id="cf-h">ComfyUI</h2>
    <p class="row" style="gap:8px;align-items:center"><span class="cdot ${v.tone}" aria-hidden="true"></span>${esc(v.text)}</p>
    ${hint ? `<p class="faint">${esc(hint)}</p>` : ""}
    ${v.reason ? `<p class="muted">${esc(v.reason)}</p>` : ""}
    <div class="row wrap" style="justify-content:flex-end;gap:8px">
      <button type="button" class="btn-ghost" data-k="close">Đóng</button>
      <button type="button" class="btn-ghost" data-k="free"${dis(v.canFree)}>Dỡ model</button>
      <button type="button" class="btn" data-k="stop"${dis(v.canStop)}>Tắt ComfyUI</button>
    </div></div>`);
  ov.querySelector('[data-k="close"]').addEventListener("click", closeDialog);
  ov.querySelector('[data-k="free"]').addEventListener("click", async () => {
    closeDialog();
    const r = await ctx.api.comfy_free();
    ctx.toast(r && r.error ? r.error.message : "Đã dỡ model khỏi RAM");
    refreshComfy();
  });
  ov.querySelector('[data-k="stop"]').addEventListener("click", async () => {
    const ok = await ask(ctx, { title: "Tắt ComfyUI?", lines: ["Lần render sau sẽ tự bật lại, mất khoảng 1 phút."], ok: "Tắt" });
    if (!ok) return;
    const r = await ctx.api.comfy_stop();
    ctx.toast(r && r.error ? r.error.message : "Đã tắt ComfyUI");
    refreshComfy();
  });
}

function closeDialog() { overlay.innerHTML = ""; }
ctx.dialog = (html) => {
  overlay.innerHTML = `<div class="dim" role="presentation">${html}</div>`;
  const d = overlay.querySelector('[role="dialog"]');
  if (d) { d.setAttribute("aria-modal", "true"); (d.querySelector("button") || d).focus(); }
  return overlay;
};
ctx.closeDialog = closeDialog;

function stepItems(step) {
  const group = step.startsWith("3") ? "3" : step;
  return WIZ_STEPS.map(([k, name]) => {
    const target = k === "3" ? "3a" : k;
    const open = canEnter(target, state);
    const done = k === "3" ? !!state.angle && step === "3b" : stepDone(k, state);
    const cur = k === group;
    const dot = done && !cur ? ico("check", 14) : k;
    const inner = `<span class="dot">${dot}</span>${esc(name)}`;
    const body = open && !cur ? `<a href="#new/${target}">${inner}</a>` : `<span style="display:inline-flex;align-items:center;gap:8px;min-height:44px">${inner}</span>`;
    return `<li class="${done && !cur ? "done" : ""}"${cur ? ' aria-current="step"' : ""}>${body}</li>`;
  }).join("");
}

function wizardFrame(main, step) {
  const label = state.product ? `Video mới · ${esc(state.product)}` : "Video mới";
  const items = stepItems(step);
  const withAside = ["1", "2", "3a", "3b"].includes(step);
  const aside = withAside
    ? `<aside class="card flat col" aria-label="Claude gợi ý"><div class="row"><span class="chip">${ico("spark", 16)}</span><h3 class="grow">Claude gợi ý</h3></div><div id="wiz-aside" class="muted">Gợi ý sẽ hiện ở đây khi bạn làm bước này.</div></aside>`
    : "";
  main.innerHTML = `
  <div style="display:flex;flex-direction:column;min-height:100%">
    <div class="page" style="flex:1;width:100%">
      <div class="crumbs"><a href="#home">Trang chủ</a><span>/</span><span>${label}</span><span class="saved" id="draft-wrap">${draftHtml()}</span></div>
      <ol class="steps" aria-label="Các bước">${items}</ol>
      <div class="wiz-body${withAside ? "" : " solo"}">
        <section id="wiz-main" class="col" aria-label="${esc(STEP_NAMES[step])}"></section>
        ${aside}
      </div>
    </div>
    <div class="bottombar">
      <button type="button" class="btn-ghost" id="wiz-back">← Quay lại</button>
      <span class="note" id="wiz-note"></span>
      <button type="button" class="btn" id="wiz-next" disabled>Tiếp tục</button>
    </div>
  </div>`;
  const prev = STEPS[STEPS.indexOf(step) - 1];
  document.getElementById("wiz-back").addEventListener("click", () => ctx.go(prev ? `#new/${prev}` : "#home"));
  const nextBtn = document.getElementById("wiz-next");
  const render = bodies[step] || bodies["1"];
  const wiz = { main: document.getElementById("wiz-main"), aside: document.getElementById("wiz-aside"), next: nextBtn, note: document.getElementById("wiz-note"), blocked: false };
  /** Màn bước gọi sau khi đổi state: tính lại dấu ✓ trên thanh bước và nút Tiếp tục. */
  wiz.refresh = () => {
    const ol = main.querySelector("ol.steps");
    if (ol) ol.innerHTML = stepItems(step);
    nextBtn.disabled = wiz.blocked || !nextStep(step, state);
  };
  nextBtn.disabled = !nextStep(step, state);
  nextBtn.onclick = () => { const t = nextStep(step, state); if (t) ctx.go(`#new/${t}`); };
  render(ctx, wiz, step);
}

async function route() {
  const { route: r, step, id } = parseHash(location.hash);
  closeDialog();
  if (r === "new" && !canEnter(step, state)) { ctx.go("#new/1"); return; }
  const main = shell(r);
  window.scrollTo(0, 0);
  if (r === "new") { wizardFrame(main, step); return; }
  if (r === "products" && id) { await productDetail.render(ctx, main, id); return; }
  const screens = { home, products, videos, library, settings, doctor, chars, setup };
  if (screens[r]) { await screens[r].render(ctx, main); return; }
  const page = document.createElement("div");
  page.className = "page";
  const h1 = document.createElement("h1");
  h1.textContent = "Không tìm thấy";
  page.appendChild(h1);
  main.innerHTML = "";
  main.appendChild(page);
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { closeDialog(); return; }
  if (!(e.ctrlKey || e.metaKey)) return;
  const k = e.key.toLowerCase();
  if (k === "n") { e.preventDefault(); ctx.resetWizard(); ctx.go("#new/1"); if (location.hash === "#new/1") route(); }
  else if (k === "s") { e.preventDefault(); document.dispatchEvent(new CustomEvent("ugc:save")); }
  else if (e.key === "Enter") {
    e.preventDefault();
    const btn = document.getElementById("wiz-next");
    if (btn && !btn.disabled) btn.click();
  }
});
window.addEventListener("hashchange", route);

async function refreshDoctorBadge() {
  try {
    const r = await ctx.api.doctor();
    ctx.doctorBadge = r && r.checks ? r.checks.filter((c) => !c.ok).length : 0;
  } catch (_) { ctx.doctorBadge = 0; }
}

(async function boot() {
  ctx.api = await getApi();
  const s = await ctx.api.get_settings();
  if (s && !s.error) ctx.applyTheme(s.theme);
  try { const v = await ctx.api.app_version(); ctx.version = v && !v.error ? v : null; } catch (_) { ctx.version = null; }
  await refreshDoctorBadge();
  // Lần đầu mở (không có hash): thiếu thành phần hoặc cài dở thì vào #setup; không thì giữ cách cũ (#doctor một lần)
  if (!location.hash) {
    let needSetup = false;
    try { const st = await ctx.api.setup_status(); needSetup = !!(st && !st.error && st.needed); } catch (_) { needSetup = false; }
    if (needSetup) {
      history.replaceState(null, "", "#setup");
    } else if (!localStorage.getItem("ugc_doctor_seen")) {
      localStorage.setItem("ugc_doctor_seen", "1");
      history.replaceState(null, "", "#doctor");
    }
  }
  await route();
  refreshComfy();
  setInterval(refreshComfy, 10000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshComfy(); });
})();
