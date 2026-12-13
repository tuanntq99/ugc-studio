/** Dựng DOM an toàn: chữ luôn vào bằng textContent, không bao giờ innerHTML. */
export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== "list") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c != null && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}

/**
 * Chép vào clipboard: navigator.clipboard (cần secure context), rồi textarea + execCommand (WebView2 file://).
 * Cả hai thất bại thì chọn sẵn chữ trong `fallbackEl` để người dùng Ctrl+C.
 */
export async function copyText(text, fallbackEl) {
  try { await navigator.clipboard.writeText(text); return true; } catch (_) {}
  const prev = document.activeElement;
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (_) {}
  ta.remove();
  if (prev && typeof prev.focus === "function") prev.focus();
  if (!ok && fallbackEl) { const r = document.createRange(); r.selectNodeContents(fallbackEl); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }
  return ok;
}
