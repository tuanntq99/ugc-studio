"""Danh sách cụm cấm nền theo ngành hàng (gộp thêm banned_extra do Claude đề xuất ở build_product)."""
import json

from . import paths

DISCLAIMER = "Thực phẩm này không phải là thuốc và không có tác dụng thay thế thuốc chữa bệnh."

# Nguồn: products/sac-ngoc-khang/product.json (đã dùng thật); đọc lúc gọi, dự phòng bản chép dưới đây.
_TPBVSK_FALLBACK = ["trị", "chữa", "điều trị", "khỏi", "hết nám", "đặc trị", "thần dược", "cam kết", "100%",
                    "trẻ hóa vượt bậc", "đào thải nám", "thay thế thuốc", "không tác dụng phụ", "bác sĩ khuyên"]
# Mỹ phẩm / gia dụng / điện tử: danh sách ngắn do người làm tự soạn từ quy ước quảng cáo phổ biến
# (không hứa hiệu quả tuyệt đối, không so sánh/thổi phồng). Chưa đối chiếu luật quảng cáo; người bán tự kiểm.
_COSMETIC = ["trị", "chữa", "điều trị", "đặc trị", "hết nám", "thần dược", "cam kết", "100%", "vĩnh viễn",
             "trắng ngay lập tức", "không tác dụng phụ", "bác sĩ khuyên"]
_HOME = ["số 1", "tốt nhất", "rẻ nhất", "cam kết", "100%", "vĩnh viễn", "không bao giờ hỏng"]
_ELECTRONIC = ["số 1", "tốt nhất", "rẻ nhất", "cam kết", "100%", "vĩnh viễn", "không bao giờ hỏng", "chống nước tuyệt đối"]


def _is_tpbvsk(category: str) -> bool:
    c = (category or "").lower()
    return "thực phẩm bảo vệ sức khỏe" in c or "tpbvsk" in c or "thực phẩm chức năng" in c


def needs_disclaimer(category: str) -> bool:
    return _is_tpbvsk(category)


def _tpbvsk() -> list[str]:
    try:
        p = json.loads((paths.DATA_ROOT / "products/sac-ngoc-khang/product.json").read_text(encoding="utf-8"))
        return list(p["banned_phrases"])
    except (OSError, KeyError, ValueError):
        return list(_TPBVSK_FALLBACK)


def base_for(category: str) -> list[str]:
    c = (category or "").lower()
    if _is_tpbvsk(category):
        return _tpbvsk()
    if "mỹ phẩm" in c or "làm đẹp" in c or "dưỡng" in c:
        return list(_COSMETIC)
    if "điện tử" in c or "công nghệ" in c:
        return list(_ELECTRONIC)
    if "gia dụng" in c:
        return list(_HOME)
    return ["cam kết", "100%", "số 1", "tốt nhất"]
