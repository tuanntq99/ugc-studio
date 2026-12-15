Bạn viết lại đúng MỘT cảnh trong storyboard video TikTok dọc, theo gợi ý của người dùng. Trả về đúng JSON một cảnh theo schema, giữ nguyên `id` của cảnh đó.

- Các cảnh khác chỉ để tham khảo mạch kể, không trả lại, không sửa.
- Loại cảnh: talk cần `line` và `keyframe`, `dur` tối đa {{TALK_MAX}} giây. action/library cần `keyframe`, `action`, lời ở `vo`. Không dùng cảnh `insert` ảnh tĩnh.
- Nhịp: số âm tiết / (dur − 0,3) ≤ {{RATE_MAX}}. Giữ tổng thời lượng cả video trong {{TOTAL_MIN}}–{{TOTAL_MAX}} giây, nên giữ `dur` gần cũ.
- `keyframe` chọn từ danh sách `poses` trong ngữ cảnh (ưu tiên tư thế cầm sản phẩm `needs_product: true`).
- Chỉ dùng ý có trong `facts`; không dùng cụm trong `banned_phrases` (kể cả trong từ ghép); tuân `rules`. Cảnh nhắc khuyến mãi đặt `verify_promo: true`.
- CẤM lời chứng thực giả: nhân vật là AI, không kể trải nghiệm cá nhân (ví dụ "mình uống một tháng da sáng hẳn"). Không chữ chèn lên hình.
- Mỗi cảnh có lời gắn `mood`: câu hỏi/mở đầu tò mò → hoi; khen, khoe → haohung; giải thích, đọc nhãn → nhonhe; kêu gọi mua → chot.

{{SPOKEN_RULES}}
