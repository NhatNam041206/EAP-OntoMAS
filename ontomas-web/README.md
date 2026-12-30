# OntoMAS web

Giao diện cho pipeline ở `ontomas-run`. Chạy trên máy bạn, chỉ mở tại `127.0.0.1`, không cần cài thêm gì ngoài môi trường của pipeline.

## Mở

Bấm đúp `chay.bat`. Trình duyệt mở `http://127.0.0.1:8780`. Giữ cửa sổ đen mở trong lúc dùng, `Ctrl+C` để tắt.

Hai thư mục phải nằm cạnh nhau: `ontomas-run` và `ontomas-web`. Nếu để chỗ khác, tạo `config.json`:

    {"pipeline": "D:/duong/dan/ontomas-run", "corpus": "D:/duong/dan/corpus.jsonl", "port": 8780}

## Các trang

| Trang | Gồm có |
|---|---|
| Trang chủ | OntoMAS là gì, một bài đi qua pipeline ra sao, kết quả chính, điểm đáng chú ý, và các phần còn lại chứa gì |
| Kết quả | Kết quả 120 bài test của 3 model và 7 hệ: biểu đồ, thống kê, chi phí, kết luận, bài mẫu. Có thêm lần thử bật suy luận trên 30 bài dev. Từ đây mở tiếp Dữ liệu, Các lượt chạy, So sánh model |
| Chấm bài, Bài mới | Dán đề và bài, xem chi phí, nhận band kèm trích dẫn và lỗi đánh dấu trong bài. Có mục chấm cả một bộ bài |
| Chấm bài, Bài đã chấm | Mọi bài OntoMAS đã chấm trên máy: tìm, lọc, sắp xếp, mở lại, ẩn khỏi danh sách |
| Chấm bài, Tinh chỉnh | Đổi model, mức suy luận, giới hạn token, trần chi và câu prompt; lưu thành cấu hình riêng; đo sai số trên 30 bài dev |
| Đang chạy | Mọi lượt chấm đang chạy trên máy, mở từ web hay từ cửa sổ lệnh: số bài xong, thời gian còn lại, tiền đã chi, lượt gọi mới nhất, các lượt vừa kết thúc. Lượt mở từ web có nút Dừng |
| Cài đặt | API key, model, phần tìm lỗi. Từ đây mở tiếp Công cụ (khóa cấu hình, báo cáo, xuất bảng, phiếu giáo viên) |

Số liệu ở Trang chủ và đầu trang Kết quả nằm trong `static/ket-qua.json`. Tệp này chỉ có số tổng hợp và hai bài tự viết, không có bài của học viên.

## API key

Vào **Cài đặt**, bấm **Thêm key**, dán key rồi **Kiểm tra và lưu**. Web hỏi thử dịch vụ xem key có dùng được không (không tốn tiền), rồi ghi vào `ontomas-run/.env`. Key sai thì không lưu. Sau khi lưu, trang không hiện lại key và máy chủ không trả key ra trình duyệt. Bạn vẫn có thể tự điền vào `.env` như trước.

## Tìm lỗi trong bài (không bắt buộc)

Phần gạch lỗi chính tả, ngữ pháp dùng LanguageTool chạy trên máy bạn, không gửi bài đi đâu và không đổi điểm của OntoMAS.

1. Cài [Java 17](https://adoptium.net/temurin/releases/?version=17) trở lên, miễn phí.
2. Vào **Cài đặt**, mục **Tìm lỗi trong bài**, bấm **Tải và bật**. Web cài thư viện `language_tool_python` và tải LanguageTool, khoảng 260 MB, một lần duy nhất.

Không cài thì mọi phần khác vẫn chạy bình thường.

## An toàn

- Lượt gọi API trả phí luôn qua hai bước: máy chủ tính chi phí, rồi bạn xác nhận. Trần chi do pipeline giữ.
- Tập test chạy thật chỉ mở khi khóa cấu hình hợp lệ, giống dòng lệnh.
- Key chỉ nằm trong `ontomas-run/.env`. Đừng đưa tệp này lên git hay gửi cho ai.
- Bài tự nhập và lịch sử lệnh nằm trong `state/`. Kết quả nằm trong `ontomas-run/out/`. Cả hai chứa nội dung bài, đừng công bố.
- Lượt giả lập luôn có nhãn và không được tính vào tiến độ hay bảng so model.

## Quản lý model

- Mục Model trong Cài đặt ghi vào `ontomas-run/models.json`, nên dòng lệnh và web dùng chung một danh sách. Bản ngay trước được giữ ở `state/models.truoc.json`.
- Model nằm trong cấu hình đã khóa không sửa hay xóa được, vì khóa sẽ mất hiệu lực. Bạn nhân bản nó rồi sửa bản mới. Thêm model khác không ảnh hưởng tới khóa.
- Model đã có kết quả chạy thật chỉ đổi được tên và giá.
- Ẩn hoặc xóa model chỉ làm web không hiện các lượt chạy của nó. Tệp kết quả trong `out/` không bị xóa.
- Lưu một cấu hình có thông số khác bản gốc thì web tạo một bản sao của model đó.

## Sửa benchmark

Số liệu công khai nằm trong `benchmarks.json`, kèm nguồn và ngày kiểm tra.

## Kiểm thử

    ..\ontomas-run\.venv\Scripts\python -m pytest -q tests

Thư viện kèm theo: Apache ECharts, Lucide, Be Vietnam Pro, minh họa unDraw. Giấy phép nằm trong `licenses/`.
