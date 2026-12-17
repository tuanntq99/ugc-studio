/** Vùng an toàn 9:16 (TikTok Shop có giỏ hàng, TikTok chuẩn, Reels/Shorts) & vị trí mô phỏng phụ đề. */

export const SAFE_ZONE_MODES = [
  { id: "off", label: "Tắt" },
  { id: "tiktok_shop", label: "TikTok Shop (giỏ hàng)" },
  { id: "tiktok_std", label: "TikTok chuẩn" },
  { id: "reels", label: "Reels / Shorts" },
];

const SUB_BOTTOM_PCT = {
  tiktok_shop: "42%",
  tiktok_std: "35%",
  reels: "28%",
  off: "14%",
};

/** CSS style đặt khối phụ đề mô phỏng khớp 100% với MarginV trong pipeline/subtitles.py. */
export function subtitlePreviewStyle(mode = "tiktok_shop") {
  const bottom = SUB_BOTTOM_PCT[mode] || SUB_BOTTOM_PCT.tiktok_shop;
  return `bottom:${bottom};left:11%;right:17%`;
}

/** SVG overlay viewBox 1080×1920 phủ trên khung preview/video để né vùng che UI mạng xã hội. */
export function safeZoneOverlayHtml(mode = "off") {
  if (!mode || mode === "off") return "";
  // Thông số 1080x1920: trên ~240px; phải 160px; đáy: TikTok Shop Product Anchor ~960px (50%), TikTok chuẩn 660px (34%), Reels 538px (28%)
  const botH = mode === "tiktok_shop" ? 960 : mode === "reels" ? 538 : 660;
  const topH = mode === "reels" ? 210 : 240;
  const rightW = mode === "tiktok_shop" ? 180 : 150;
  const leftW = 72;
  const safeW = 1080 - leftW - rightW;
  const safeH = 1920 - topH - botH;
  const botLabel = mode === "tiktok_shop"
    ? "Vùng giỏ hàng TikTok Shop + Caption (~50% đáy)"
    : mode === "reels"
      ? "Vùng caption & điều hướng Reels/Shorts (~28% đáy)"
      : "Vùng caption & nút CTA TikTok (~34% đáy)";

  return `<svg class="sz-svg" viewBox="0 0 1080 1920" preserveAspectRatio="none" aria-hidden="true">
    <rect x="0" y="0" width="1080" height="${topH}" fill="rgba(220,38,38,0.28)" />
    <rect x="0" y="${1920 - botH}" width="1080" height="${botH}" fill="rgba(245,158,11,0.30)" />
    <rect x="${1080 - rightW}" y="${topH}" width="${rightW}" height="${safeH}" fill="rgba(220,38,38,0.22)" />
    <rect x="0" y="${topH}" width="${leftW}" height="${safeH}" fill="rgba(220,38,38,0.16)" />
    <rect x="${leftW}" y="${topH}" width="${safeW}" height="${safeH}" fill="none" stroke="#34D399" stroke-width="6" stroke-dasharray="22 14" />
    <text x="540" y="${Math.round(topH * 0.60)}" text-anchor="middle" fill="#FFFFFF" font-size="38" font-weight="700" font-family="sans-serif">Tránh che trên (${topH}px)</text>
    <text x="540" y="${1920 - Math.round(botH * 0.55)}" text-anchor="middle" fill="#FFF7ED" font-size="38" font-weight="800" font-family="sans-serif">${botLabel}</text>
  </svg>`;
}

