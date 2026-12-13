/** Đèn ComfyUI ở thanh bên: hàm thuần, nhận kết quả api.comfy_status(). */
const WARN_GB = 4;   // vàng khi giữ ≥ 4 GB RAM

const gb = (v) => (Math.round(v * 10) / 10).toFixed(1).replace(".", ",");

export function lightView(st) {
  const none = { canFree: false, canStop: false, reason: "" };
  if (!st || st.error || !["off", "idle", "busy"].includes(st.state)) return { tone: "off", text: "ComfyUI: không rõ", ...none };
  if (st.state === "off") return { tone: "off", text: "ComfyUI: tắt", ...none };
  if (st.state === "busy") {
    const n = Number(st.queue) > 0 ? ` · ${Number(st.queue)} việc` : "";
    return { tone: "busy", text: `ComfyUI: đang làm${n}`, ...none, reason: "Đang có việc trong hàng đợi" };
  }
  const ram = typeof st.ram_gb === "number" && Number.isFinite(st.ram_gb) ? st.ram_gb : null;
  const text = `ComfyUI: rảnh · ${ram === null ? "RAM ?" : `${gb(ram)} GB RAM`}`;
  const tone = ram !== null && ram >= WARN_GB ? "warn" : "ok";
  if (st.render_active) return { tone, text, ...none, reason: "App đang render" };
  return { tone, text, canFree: true, canStop: true, reason: "" };
}

export function hintLine(st) {
  if (!st || !Number.isInteger(st.free_min) || !Number.isInteger(st.kill_min)) return "";
  return `Tự dỡ model sau ${st.free_min} phút rảnh, tự tắt sau ${st.kill_min} phút.`;
}
