/** ④ Ghép ảnh — chọn keyframe cho từng tư thế rồi sang ⑤ render. */
import { h } from "../lib/dom.js";
import { ask } from "../lib/dialog.js";
import { loadImage } from "../lib/img.js";
import {
  faceChip, faceText, labelChip, missingText, poseAction, poseChip,
} from "../lib/renderfmt.js";
import { fmtElapsed } from "../format.js";

const THUMB_STYLE = "width:54px;height:96px;flex:0 0 auto;border-radius:8px;overflow:hidden";

export async function render(ctx, wiz) {
  const api = ctx.api;
  const vid = ctx.currentVid();
  wiz.main.append(h("h1", {}, "④ Ghép ảnh"));

  if (!vid) {
    wiz.main.append(h("div", { class: "alert", role: "alert" },
      "Chưa có video — quay lại bước ③ và lưu storyboard trước."));
    wiz.blocked = true;
    wiz.refresh();
    return;
  }

  wiz.main.append(h("p", { class: "faint", style: "margin-top:-6px" },
    `video: ${vid}${ctx.state.product ? " · " + ctx.state.product : ""}`));

  let info = null;
  let selectedPose = null;
  let selSeed = null;
  let candidates = null;
  let busyPose = null;
  let prog = null;
  let panelErr = "";
  let timer = null;
  let picking = false;
  let idleTicks = 0;        // job biến mất (vd. app vừa mở lại) → thôi chờ sau vài nhịp

  // ----- khung màn hình -----
  const leftTitle = h("h2", {}, "Tư thế cần cho video");
  const list = h("div", { class: "col", style: "gap:0" });
  const left = h("section", { class: "card col", "aria-label": "Tư thế cần cho video", style: "flex:1 1 460px;min-width:320px" },
    leftTitle, list);

  const panelTitle = h("h2", {}, "Ứng viên");
  const progLine = h("div", { role: "status", style: "font-weight:700" });
  const barFill = h("div", { style: "height:100%;width:0%;background:var(--pri);border-radius:999px;transition:width .2s" });
  const progBar = h("div", {
    role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0",
    style: "height:10px;background:var(--track);border-radius:999px;overflow:hidden",
  }, barFill);
  const progClock = h("span", { class: "faint" });
  const cancelBtn = h("button", { type: "button", class: "btn-ghost btn-sm", style: "border-color:var(--badfg);color:var(--badfg)" }, "Hủy");
  const progBox = h("div", { class: "col", style: "gap:8px" }, progLine, progBar,
    h("div", { class: "row", style: "justify-content:space-between;align-items:center" }, progClock, cancelBtn));

  const errMsg = h("span", {});
  const errBox = h("div", { class: "alert", role: "alert", hidden: true },
    h("div", { class: "row wrap", style: "gap:10px;align-items:center" }, errMsg,
      h("button", {
        type: "button", class: "btn-ghost btn-sm", style: "border-color:var(--badfg);color:var(--badfg)",
        onclick: () => api.open_log(vid),
      }, "Xem log")));

  const body = h("div", { class: "col", style: "gap:12px" });
  const pickBtn = h("button", { type: "button", class: "btn", disabled: true, hidden: true }, "Chốt khung này");
  const footer = h("div", { class: "col", style: "gap:8px" }, pickBtn,
    h("p", { class: "faint", style: "margin:0" }, "Khung cũ (nếu có) sẽ được sao lưu thành .bak.png."));
  const panel = h("section", { class: "card col", "aria-label": "Ứng viên", style: "flex:1 1 340px;min-width:300px" },
    panelTitle, progBox, errBox, body, footer);

  const wrap = h("div", { class: "row wrap", style: "gap:18px;align-items:flex-start" }, left, panel);

  cancelBtn.addEventListener("click", async () => {
    cancelBtn.disabled = true;
    cancelBtn.textContent = "Đang hủy…";
    await api.render_cancel(vid);
  });
  pickBtn.addEventListener("click", onPick);

  // ----- trạng thái / lỗi -----
  function syncErr() {
    errBox.hidden = !panelErr;
    errMsg.textContent = panelErr;
  }

  function renderProgress() {
    progBox.hidden = !busyPose;
    if (!busyPose) return;
    const p = prog;
    if (busyPose !== selectedPose) {
      progLine.textContent = `Đang tạo ứng viên cho ${busyPose}…`;
    } else if (p && p.total) {
      progLine.textContent = `Đang tạo ứng viên · seed ${Math.min(p.step || 1, p.total)}/${p.total}`;
    } else {
      progLine.textContent = "Đang tạo ứng viên…";
    }
    const pct = p && p.total ? Math.round((100 * Math.max(0, (p.step || 1) - 1)) / p.total) : 0;
    barFill.style.width = `${pct}%`;
    progBar.setAttribute("aria-valuenow", String(pct));
    progClock.textContent = p && p.elapsed != null ? `đã chạy ${fmtElapsed(p.elapsed)}` : "";
    cancelBtn.disabled = false;
    cancelBtn.textContent = "Hủy";
  }

  // ----- danh sách tư thế -----
  function thumbEl(rel) {
    const box = h("div", { class: "slot tall", style: THUMB_STYLE });
    if (!rel) {
      box.style.fontSize = "20px";
      box.append("＋");
      return box;
    }
    loadImage(api, rel, "data").then((im) => {
      if (!box.isConnected) return;
      if (im && im.data_url) {
        box.textContent = "";
        box.append(h("img", { src: im.data_url, alt: "", style: "width:100%;height:100%;object-fit:cover;display:block" }));
      } else {
        box.style.fontSize = "20px";
        box.textContent = "＋";
      }
    });
    return box;
  }

  function actionLabel(act) {
    if (act === "gen") return "Tạo ứng viên";
    if (act === "more") return "Tạo thêm seed";
    return "Đổi khung";
  }

  function poseRow(p) {
    const chip = poseChip(p.status, p.candidates);
    const sel = h("button", {
      type: "button", class: "row grow",
      "aria-pressed": selectedPose === p.pose ? "true" : "false",
      style: "gap:12px;align-items:center;background:none;border:0;padding:6px;border-radius:12px;text-align:left;font:inherit;color:inherit;cursor:pointer;min-width:0",
    },
      thumbEl(p.thumb),
      h("div", { class: "col", style: "gap:6px;min-width:0" },
        h("div", { class: "mono", style: "font-weight:700;overflow-wrap:anywhere" }, p.pose),
        h("div", { class: "row wrap", style: "gap:6px;align-items:center" },
          h("span", { class: "chip " + chip.cls }, chip.text),
          h("span", { class: "faint" }, "dùng ở"),
          ...p.shots.map((id) => h("span", { class: "chip n" }, id)))));
    sel.addEventListener("click", () => selectPose(p.pose));
    const actBtn = h("button", {
      type: "button", class: "btn-ghost btn-sm", disabled: !!busyPose,
      onclick: () => onAction(p),
    }, actionLabel(poseAction(p.status)));
    return h("div", {
      class: "row",
      style: `gap:8px;align-items:center;padding:6px 0;border-top:1px solid var(--line);${selectedPose === p.pose ? "background:var(--surf2);border-radius:12px" : ""}`,
    }, sel, actBtn);
  }

  function drawRows() {
    leftTitle.textContent = `Tư thế cần cho video (${info ? info.poses.length : 0})`;
    list.textContent = "";
    for (const p of (info ? info.poses : [])) list.append(poseRow(p));
  }

  // ----- panel ứng viên -----
  function candCard(c) {
    const selected = selSeed === c.seed;
    const imgBox = h("div", { class: "slot tall", style: "width:100%;height:auto;aspect-ratio:9/16;overflow:hidden" });
    loadImage(api, c.rel, "data").then((im) => {
      if (!imgBox.isConnected) return;
      if (im && im.data_url) {
        imgBox.append(h("img", { src: im.data_url, alt: "", style: "width:100%;height:100%;object-fit:cover;display:block" }));
      }
    });
    const chips = [faceChip(c.face, c.face_ok), labelChip(c.label)].filter(Boolean);
    const meta = h("div", { class: "col", style: "gap:4px;min-width:0" },
      h("div", { class: "row", style: "justify-content:space-between;align-items:center" },
        h("span", { class: "mono" }, `s${c.seed}`),
        h("span", { class: "faint" }, faceText(c.face))),
      chips.length ? h("div", { class: "chips" }, ...chips.map((ch) => h("span", { class: "chip " + ch.cls }, ch.text))) : null);
    return h("label", {
      style: `display:flex;flex-direction:column;gap:6px;padding:8px;border:2px solid ${selected ? "var(--pri)" : "var(--line)"};border-radius:12px;background:var(--surf);cursor:pointer`,
    },
      h("input", { type: "radio", name: "cand", value: String(c.seed), checked: selected }),
      imgBox, meta);
  }

  function renderPanel() {
    panelTitle.textContent = selectedPose ? `Ứng viên — "${selectedPose}"` : "Ứng viên";
    syncErr();
    renderProgress();
    body.textContent = "";
    pickBtn.disabled = true;
    pickBtn.hidden = !selectedPose;
    if (!selectedPose) {
      body.append(h("p", { class: "muted", style: "margin:0" }, "Chọn một tư thế bên trái để xem ứng viên."));
      return;
    }
    if (!candidates) {
      body.append(h("p", { class: "muted", style: "margin:0" }, "Đang tải ứng viên…"));
      return;
    }
    if (candidates.review) {
      const board = h("div", { style: "max-height:240px;overflow-y:auto;border-radius:12px;background:var(--slot);display:flex;justify-content:center" });
      body.append(board);
      loadImage(api, candidates.review, "data").then((im) => {
        if (!board.isConnected) return;
        if (im && im.data_url) board.append(h("img", { src: im.data_url, alt: "Bảng xem ứng viên", style: "width:100%;display:block" }));
      });
    }
    const cands = candidates.candidates || [];
    if (!cands.length) {
      body.append(h("p", { class: "muted", style: "margin:0" }, "Chưa có ứng viên nào. Bấm “Tạo ứng viên” để bắt đầu."));
      return;
    }
    const grid = h("div", { style: "display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:10px" });
    for (const c of cands) grid.append(candCard(c));
    grid.addEventListener("change", (e) => {
      const t = e.target;
      if (!t || t.name !== "cand") return;
      selSeed = Number(t.value);
      for (const lab of grid.querySelectorAll("label")) lab.style.borderColor = "var(--line)";
      const lab = t.closest("label");
      if (lab) lab.style.borderColor = "var(--pri)";
      pickBtn.disabled = busyPose === selectedPose;
    });
    body.append(grid);
    pickBtn.disabled = selSeed == null || busyPose === selectedPose;
  }

  async function loadCandidates(pose) {
    const d = await api.keyframe_candidates(vid, pose);
    if (!wiz.main.isConnected || selectedPose !== pose) return;
    if (d.error) {
      candidates = null;
      panelErr = d.error.message;
      renderPanel();
      return;
    }
    candidates = d;
    panelErr = "";
    renderPanel();
  }

  function selectPose(pose) {
    if (selectedPose === pose) return Promise.resolve();
    selectedPose = pose;
    selSeed = null;
    candidates = null;
    panelErr = "";
    drawRows();
    renderPanel();
    return loadCandidates(pose);
  }

  // ----- tạo ứng viên -----
  async function onAction(p) {
    if (busyPose) return;
    const act = poseAction(p.status);
    if (act === "change" && p.candidates > 0) {
      selectPose(p.pose);
      return;
    }
    await selectPose(p.pose);
    if (!wiz.main.isConnected) return;
    const seeds = (candidates && candidates.candidates ? candidates.candidates : []).map((c) => c.seed);
    const start = act === "more" && seeds.length ? Math.max(...seeds) + 1 : 1;
    await generate(p.pose, start, 2);
  }

  async function generate(pose, start, count) {
    panelErr = "";
    syncErr();
    const r = await api.keyframe_generate(vid, pose, start, count);
    if (!wiz.main.isConnected) return;
    if (r.error) {
      panelErr = r.error.message;
      renderPanel();
      return;
    }
    startWatch(pose);
  }

  function startWatch(pose) {
    busyPose = pose;
    prog = null;
    idleTicks = 0;
    drawRows();
    renderPanel();
    clearTimeout(timer);
    timer = setTimeout(tick, 800);
  }

  async function tick() {
    timer = null;
    if (!busyPose) return;
    if (!wiz.main.isConnected) { busyPose = null; prog = null; return; }
    let st;
    try {
      st = await api.keyframe_status(vid, busyPose);
    } catch (e) {
      st = { error: { message: String((e && e.message) || e) } };
    }
    if (!busyPose || !wiz.main.isConnected) return;
    if (st.error) { await finishWatch(st.error.message); return; }
    if (st.state === "running") {
      idleTicks = 0;
      prog = st.progress;
      renderProgress();
      timer = setTimeout(tick, 1000);
      return;
    }
    if (st.state === "idle" && ++idleTicks < 8) { timer = setTimeout(tick, 1000); return; }
    await finishWatch(st.state === "error" ? (st.message || "Pipeline dừng giữa chừng") : "");
  }

  async function finishWatch(errText) {
    busyPose = null;
    prog = null;
    clearTimeout(timer);
    timer = null;
    if (errText) panelErr = errText;
    await refreshPoses();
  }

  // ----- chốt khung -----
  async function onPick() {
    if (!selectedPose || selSeed == null || busyPose || picking) return;
    picking = true;   // chặn bấm đúp: lần hai sẽ tưởng khung vừa chốt là "khung cũ"
    pickBtn.disabled = true;
    try {
      await doPick(selectedPose, selSeed);
    } finally {
      picking = false;
      if (wiz.main.isConnected) pickBtn.disabled = selSeed == null || !!busyPose;
    }
  }

  async function doPick(pose, seed) {
    panelErr = "";
    syncErr();
    let r = await api.keyframe_pick(vid, pose, seed, false);
    if (!wiz.main.isConnected) return;
    if (r.error) {
      panelErr = r.error.message;
      renderPanel();
      return;
    }
    if (r.exists) {
      const yes = await ask(ctx, {
        title: "Khung cũ sẽ được sao lưu (.bak.png)",
        lines: [`Tư thế "${pose}" đã có khung chốt. Chốt ứng viên s${seed} thay vào?`,
          "Khung cũ được giữ thành .bak.png."],
        ok: "Chốt khung này", cancel: "Hủy",
      });
      if (!yes || !wiz.main.isConnected) return;
      r = await api.keyframe_pick(vid, pose, seed, true);
      if (!wiz.main.isConnected) return;
      if (r.error) {
        panelErr = r.error.message;
        renderPanel();
        return;
      }
    }
    ctx.toast(`Đã chốt khung ${pose}`);
    await refreshPoses();
  }

  // ----- đồng bộ trạng thái -----
  function updateBottom() {
    if (!info) return;
    wiz.note.textContent = missingText(info.missing);
    wiz.next.textContent = "Sang render →";
    wiz.blocked = !info.ready;
    wiz.refresh();
    wiz.next.disabled = !info.ready;
  }

  async function refreshPoses() {
    const r = await api.keyframe_poses(vid);
    if (!wiz.main.isConnected) return;
    if (r.error) {
      panelErr = r.error.message;
      renderPanel();
      return;
    }
    info = r;
    ctx.state.kf = { vid, ready: r.ready };
    drawRows();
    updateBottom();
    if (selectedPose && !r.poses.some((p) => p.pose === selectedPose)) {
      selectedPose = null;
      selSeed = null;
      candidates = null;
    }
    if (selectedPose) await loadCandidates(selectedPose);
    else renderPanel();
  }

  // ----- tải lần đầu -----
  let loaded;
  try {
    loaded = await api.keyframe_poses(vid);
  } catch (e) {
    loaded = { error: { message: String((e && e.message) || e) } };
  }
  if (!wiz.main.isConnected) return;
  if (loaded.error) {
    wiz.main.append(h("div", { class: "alert", role: "alert" },
      h("div", { class: "row wrap", style: "gap:10px;align-items:center" },
        h("span", {}, loaded.error.message),
        h("button", {
          type: "button", class: "btn-ghost btn-sm", style: "border-color:var(--badfg);color:var(--badfg)",
          onclick: () => api.open_log(vid),
        }, "Xem log"))));
    wiz.blocked = true;
    wiz.refresh();
    return;
  }
  info = loaded;
  ctx.state.kf = { vid, ready: info.ready };

  if (!info.poses.length) {
    wiz.main.append(h("div", { class: "card col", style: "gap:14px;align-items:flex-start" },
      h("p", { style: "margin:0;font-weight:700" }, "Kịch bản này không cần keyframe mới."),
      h("button", { type: "button", class: "btn", onclick: () => ctx.go("#new/5") }, "Sang render →")));
    updateBottom();
    return;
  }

  wiz.main.append(wrap);
  drawRows();
  updateBottom();
  // Rời ④ rồi quay lại khi job vẫn chạy: tìm tư thế đang tạo để hiện lại tiến độ + nút Hủy.
  let running = null;
  for (const p of info.poses) {
    let st;
    try { st = await api.keyframe_status(vid, p.pose); } catch (_) { st = null; }
    if (!wiz.main.isConnected) return;
    if (st && st.state === "running") { running = p.pose; break; }
  }
  const first = info.poses.find((p) => p.pose === running)
    || info.poses.find((p) => p.status === "cand") || info.poses[0];
  selectPose(first.pose);
  if (running) startWatch(running);
}
