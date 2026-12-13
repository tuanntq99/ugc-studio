import { esc } from "./esc.js";
import { fmtElapsed } from "./format.js";

/**
 * Theo dõi việc nền: gọi job_status mỗi 500 ms, hiện dòng role=status + đồng hồ + Hủy.
 * `host` là phần tử chứa dòng trạng thái (có thể null). Trả Promise<{state, result?, error?}>.
 */
export function poll(api, jobId, { host = null, label = "Đang xử lý", interval = 500 } = {}) {
  return new Promise((resolve) => {
    let line = null;
    if (host) {
      line = document.createElement("div");
      line.className = "jobline";
      line.setAttribute("role", "status");
      line.innerHTML = `<span class="grow"><span data-k="label">${esc(label)}</span> · <span data-k="clock">0 s</span></span><button type="button" class="btn-sm" data-k="cancel">Hủy</button>`;
      line.querySelector('[data-k="cancel"]').addEventListener("click", () => {
        api.job_cancel(jobId);
        line.querySelector('[data-k="cancel"]').disabled = true;
      });
      host.appendChild(line);
    }
    const tick = async () => {
      let st;
      try {
        st = await api.job_status(jobId);
      } catch (e) {
        st = { state: "error", error: { kind: "bridge", message: "Mất kết nối với ứng dụng." } };
      }
      if (st && st.error && !st.state) st = { state: "error", error: st.error };
      if (line) {
        line.querySelector('[data-k="clock"]').textContent = fmtElapsed(st.elapsed_s || 0);
        if (st.step) line.querySelector('[data-k="label"]').textContent = st.step;
      }
      if (st.state === "running" || st.state === "queued" || st.state === "pending") {
        setTimeout(tick, interval);
        return;
      }
      if (line) line.remove();
      resolve(st);
    };
    tick();
  });
}
