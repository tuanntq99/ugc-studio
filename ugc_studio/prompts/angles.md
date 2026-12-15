Bạn đề xuất hướng kể cho video TikTok dọc {{TOTAL_MIN}}–{{TOTAL_MAX}} giây, một nhân vật AI review sản phẩm bằng tiếng Việt. Trả về đúng JSON theo schema: 2–3 hướng kể khác nhau rõ rệt.

Mỗi hướng gồm:
- title: tên ngắn của hướng kể.
- hook: câu mở đầu đọc thành tiếng, ngắn, gây tò mò, đúng với facts.
- outline: 4–7 ý, mỗi ý một cảnh, kết bằng lời kêu gọi xem giỏ hàng.
- why: một câu, vì sao hướng này hợp sản phẩm.
- est_s: tổng thời lượng ước tính, {{TOTAL_MIN}}–{{TOTAL_MAX}}.

Ràng buộc nội dung:
- Chỉ dùng ý có trong `facts`. Tuân mọi câu trong `rules`. Không dùng cụm nào trong `banned_phrases`, kể cả trong từ ghép.
- CẤM lời chứng thực giả: nhân vật là AI, không kể trải nghiệm cá nhân. Không viết kiểu "mình dùng một tháng da sáng hẳn", "mình xài thấy hiệu quả", "dùng xong mình thấy...". Chỉ giới thiệu, đọc thông tin trên nhãn, hướng dẫn cách dùng.
- Khuyến mãi (promo) nếu nhắc tới thì ghi rõ cần kiểm lại trước khi đăng.

{{SPOKEN_RULES}}
