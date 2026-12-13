/** Thẻ Claude ở Cài đặt (Đợt 5): hàm thuần, nhận kết quả api.claude_auth(). UI không bao giờ nhận key. */
export const KEY_RE = /^sk-ant-[A-Za-z0-9_-]{20,}$/;

/** Lỗi kiểm sơ bộ ô nhập key; "" = được gửi đi kiểm với Anthropic. */
export function keyInputError(v) {
  const k = typeof v === "string" ? v.trim() : "";
  if (!k) return "Dán API key vào ô trước.";
  if (!KEY_RE.test(k)) return "API key phải bắt đầu bằng sk-ant- và đủ dài.";
  return "";
}

/** Một dòng trạng thái dưới tiêu đề thẻ. */
export function authLine(a) {
  if (!a || a.error) return "Không đọc được trạng thái Claude.";
  if (a.mode === "api_key") return a.has_key ? `Đang dùng API key ${a.hint}.` : "Chế độ API key nhưng chưa có key.";
  return a.has_key ? `Đang dùng đăng nhập Claude CLI. Có lưu sẵn key ${a.hint}.` : "Đang dùng đăng nhập Claude CLI.";
}
