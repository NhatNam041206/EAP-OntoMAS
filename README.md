# EAP-OntoMAS

Chấm IELTS Writing Task 2 bằng nhiều tác tử LLM, mỗi điểm đều kèm trích dẫn từ bài viết. Repo gồm pipeline chấm và web app để xem kết quả, chấm bài, tinh chỉnh prompt và quản lý model.

Đây là bản cài đặt lại theo đặc tả, không phải mã nguồn gốc của dự án.

## Mở web app

Cần Python 3.11 trở lên và mạng để tải thư viện ở lần đầu.

    git clone https://github.com/NhatNam041206/EAP-OntoMAS
    cd EAP-OntoMAS

- Windows: bấm đúp `chay.bat`.
- macOS, Linux: chạy `./chay.sh`.

Trình duyệt mở `http://127.0.0.1:8780`. Web app chỉ chạy trên máy bạn. Giữ cửa sổ lệnh mở trong lúc dùng.

Chưa có key vẫn xem được mọi trang và chạy được chế độ **Giả lập**, không gọi model và không tốn tiền. Điểm giả lập là số ngẫu nhiên, không dùng để kết luận.

## API key

**Muốn chạy thật thì liên hệ nam, chủ repo này, để lấy API key.** Repo không chứa key.

1. Mở trang **Cài đặt** của web app.
2. Bấm **Thêm key** ở dòng DeepInfra, dán key rồi bấm **Kiểm tra và lưu**.

Key được ghi vào `ontomas-run/.env` trên máy bạn và không hiện lại trên trang. Bạn cũng có thể tự điền vào tệp đó.

Không gửi tệp `.env` cho người khác và không đưa key vào issue hay commit. Mỗi lượt chạy thật đều hiện chi phí ước tính và chờ bạn xác nhận.

## Dịch vụ và model đang dùng

Cả ba model đều gọi qua [DeepInfra](https://deepinfra.com), dùng chung một key.

| Model | Mã trên DeepInfra | Giá vào | Giá ra |
|---|---|---|---|
| Gemma 4 31B | `google/gemma-4-31B-it` | 0,20 | 0,40 |
| DeepSeek V4.1 Flash | `deepseek-ai/DeepSeek-V4.1-Flash` | 0,14 | 0,42 |
| GLM-5.2 | `zai-org/GLM-5.2` | 0,5625 | 1,80 |

Giá là USD cho 1 triệu token, ghi trong `ontomas-run/models.json` ngày 29/12/2026. Hãy xem lại giá trên trang DeepInfra trước khi chạy nhiều.

Trang **Cài đặt** cho phép thêm, sửa, ẩn và xóa model. Ba model trên nằm trong cấu hình đã khóa nên không sửa được, nhưng có thể nhân bản rồi sửa bản mới.

## Web app có gì

| Phần | Nội dung |
|---|---|
| Trang chủ | OntoMAS hoạt động ra sao, kết quả chính, điểm đáng chú ý |
| Kết quả | Biểu đồ, thống kê, chi phí và kết luận trên 120 bài test, thêm lần thử bật suy luận trên 30 bài dev. Chỉ gồm số tổng hợp |
| Chấm bài | Chấm bài mới, xem lại bài đã chấm, tinh chỉnh model và prompt |
| Đang chạy | Theo dõi các lượt chấm đang chạy, mở từ web hay từ cửa sổ lệnh |
| Cài đặt | API key, thêm bớt model, bật phần tìm lỗi |

Phần gạch lỗi chính tả, ngữ pháp trong bài là tùy chọn. Nó cần [Java 17](https://adoptium.net/temurin/releases/?version=17) trở lên và tải LanguageTool khoảng 260 MB khi bạn bấm bật trong Cài đặt.

## Bài viết để chấm

Repo không kèm bài của học viên. Bạn có thể:

- dán một bài vào trang **Chấm bài**
- dùng hai bài mẫu tự viết có sẵn
- dùng bộ bài riêng: tạo `ontomas-web/config.json` với nội dung `{"corpus": "D:/duong/dan/corpus.jsonl"}`

Khi chạy thật, nội dung bài viết được gửi tới DeepInfra.

## Kết quả chính

120 bài test, hệ OntoMAS đầy đủ (M3), prompt b3. Sai số là số band lệch người chấm, càng thấp càng tốt.

| Model | Sai số trung bình | QWK |
|---|---|---|
| Gemma 4 31B | 0,47 | 0,57 |
| DeepSeek V4.1 Flash | 0,52 | 0,51 |
| GLM-5.2 | 0,53 | 0,53 |
| Luôn đoán band 5,5 | 0,66 | 0 |

- Tỷ lệ bài có trích dẫn sai là 1,1% với OntoMAS và khoảng 9% khi chỉ dùng một model. Tỷ lệ này tính trên 350 cặp bài và model mà cả bảy hệ đều chấm được.
- Gộp cả ba model, sai số của OntoMAS chưa phân biệt được với AutoSCORE và hai bản rút gọn của chính nó (M1, M2). Riêng với GLM-5.2, bản M1 còn sai ít hơn: 0,46 so với 0,53.
- Gộp cả ba model, OntoMAS sai ít hơn cách gọi thẳng một model (M0), nhưng phần hơn này chủ yếu đến từ DeepSeek.
- Bật suy luận cho Gemma chưa thấy chấm sát hơn, thử trên 30 bài dev.

Biểu đồ và khoảng tin cậy nằm ở trang **Kết quả** của web app.

## Lưu ý khi đọc kết quả

- `ontomas-run/config.lock.json` là cấu hình đã khóa trước khi chạy tập test: ba model trên và prompt b3. Kết quả trên tập đó là thăm dò, vì dữ liệu chỉ có một người chấm và đã mất ngắt đoạn.
- 12 luật và prompt b3 chưa được chuyên gia IELTS duyệt. Không dùng điểm này thay cho giáo viên.

## Thư mục

| Thư mục | Nội dung |
|---|---|
| `ontomas-web/` | Web app, xem [README](ontomas-web/README.md) |
| `ontomas-run/` | Pipeline và các lệnh chạy trực tiếp, xem [README](ontomas-run/README.md) |

Kết quả chạy nằm ở `ontomas-run/out/`, bài tự nhập nằm ở `ontomas-web/state/`. Cả hai chứa nội dung bài và đã được chặn khỏi Git.
