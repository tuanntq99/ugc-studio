/** Luật đi bước và đường dẫn hash. Thuần, không đụng DOM. */
export const STEPS = ["1", "2", "3a", "3b", "4", "5"];
export const ROUTES = ["home", "products", "videos", "library", "settings", "doctor", "chars", "setup", "new"];

/** Sản phẩm đã lưu còn khớp mã đang làm ở ① (s1.id)? Đổi lựa chọn/mã sau khi lưu thì không còn khớp. */
export function productSaved(state = {}) {
  const st = state || {};
  if (!st.product) return false;
  const cur = st.s1 && st.s1.chosen ? st.s1.id : null;
  return cur == null || cur === st.product;
}

/** state: {product: slug|null, step1Done, angle, s1}. ② chỉ xong khi đã lưu đúng mã đang làm. */
export function canEnter(step, state = {}) {
  if (!STEPS.includes(step)) return false;
  const st = state || {};
  const hasProduct = productSaved(st);
  switch (step) {
    case "1": return true;
    case "2": return !!st.product || !!st.step1Done;
    case "3a": return hasProduct;
    case "3b": return hasProduct && !!st.angle;
    case "4": return !!st.video || !!(st.sb && st.sb.savedVid);
    case "5": return canEnter("4", st) && (!!st.video || kfReady(st));
    default: return false;
  }
}

/** Mã video đang làm (giống ctx.currentVid): mở từ danh sách hay vừa lưu ở ③. */
function curVid(st) {
  return (st.video && st.video.id) || (st.sb && st.sb.savedVid) || null;
}

/** kf/render chỉ tính khi thuộc đúng video đang làm (kf.vid/render.vid thiếu → coi như khớp, cho tương thích). */
function ofCurrent(x, st) {
  return !!x && (x.vid == null || x.vid === curVid(st));
}

function kfReady(st) {
  return ofCurrent(st.kf, st) && !!st.kf.ready;
}

/** Dấu ✓ trên thanh bước. ① xong khi đã chọn ứng viên; ② chỉ xong khi đã lưu sản phẩm (state.product). */
export function stepDone(step, state = {}) {
  const st = state || {};
  switch (step) {
    case "1": return !!st.step1Done || !!st.product;
    case "2": return productSaved(st);
    case "4": return kfReady(st);
    case "5": return ofCurrent(st.render, st) && !!st.render.done;
    default: return false;
  }
}

/** Bước kế tiếp nếu được mở, ngược lại null (Ctrl+Enter không vượt). */
export function nextStep(step, state) {
  const i = STEPS.indexOf(step);
  const n = STEPS[i + 1];
  return i >= 0 && n && canEnter(n, state) ? n : null;
}

export function parseHash(hash) {
  const m = String(hash || "").replace(/^#/, "").split("/");
  const route = ROUTES.includes(m[0]) ? m[0] : "home";
  if (route === "products" && m[1]) {
    let id = m[1];
    try { id = decodeURIComponent(m[1]); } catch (_) { /* giữ nguyên nếu không giải mã được */ }
    return { route, step: null, id };
  }
  if (route !== "new") return { route, step: null };
  return { route, step: STEPS.includes(m[1]) ? m[1] : "1" };
}

export function themeAttr(theme) {
  return theme === "Tối" ? "toi" : "sang";
}
