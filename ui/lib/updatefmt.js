// Dòng phiên bản dưới "Cài đặt" và kết quả kiểm tra cập nhật ở màn Cài đặt.
export function versionLabel(v) {
  if (!v) return "";
  return v === "dev" ? "bản mã nguồn" : `v${v}`;
}

export function updateView(r, canUpdate) {
  if (!r || r.error) return { text: (r && r.error && r.error.message) || "Không kiểm tra được cập nhật.", canInstall: false, error: true };
  if (!canUpdate) return { text: `Bản phát hành mới nhất là v${r.latest}. Chạy từ mã nguồn: cập nhật bằng git pull.`, canInstall: false };
  if (r.newer) return { text: `Có bản mới v${r.latest} (đang dùng v${r.current}).`, canInstall: true };
  return { text: `Đang dùng bản mới nhất (v${r.current}).`, canInstall: false };
}
