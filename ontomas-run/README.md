# OntoMAS viết lại

Bản cài đặt lại pipeline EAP-OntoMAS theo đặc tả. **Đây không phải mã nguồn gốc.** Bài báo cần ghi rõ điều này.

## Cài đặt (PowerShell, trong thư mục này, Python 3.11 trở lên)

    py -m venv .venv
    .venv\Scripts\pip install -r requirements.txt
    copy .env.example .env      # rồi mở .env và điền key
    .venv\Scripts\python -m pytest -q

Muốn chạy thêm phần đối chiếu với bảng số gốc của dự án, đặt biến trước khi chạy pytest:

    $env:ONTOMAS_REF = "D:\duong\dan\ket_qua_goc"

## Chạy

Mọi lệnh gọi API thật cần `--yes`. `--max-usd` là trần cho **mỗi model**, cộng dồn trong cùng thư mục `--out`, tính cả tiền đã chi ở các lần chạy trước. Chương trình in số đã chi và số còn lại khi bắt đầu. Chạy lại cùng lệnh sẽ tiếp tục từ cache và không trả tiền lần nữa cho lượt gọi đã có kết quả hợp lệ.

    $C = "D:\duong\dan\corpus.jsonl"    # bài IELTS có điểm người chấm, không kèm trong repo
    $PY = ".venv\Scripts\python"

    # 0. Kiểm tra dữ liệu: dòng CHUA là điều kiện chưa đạt
    & $PY -m ontomas check --corpus $C

    # 1. Chạy thử 5 bài đầu của mỗi model (2 bài tự viết, 3 bài dev), tự dừng khi gặp bất thường
    & $PY -m ontomas canary --models gemma,deepseek,glm --yes

    # 2. So hai bản prompt trên 30 bài dev, mỗi bản một thư mục riêng
    & $PY -m ontomas run --corpus $C --split dev --systems M3 --prompt b1 --mode live --max-usd 2 --out out\p1 --yes
    & $PY -m ontomas run --corpus $C --split dev --systems M3 --prompt b2 --mode live --max-usd 2 --out out\p2 --yes
    & $PY -m ontomas compare-prompts --a out\p1 --b out\p2 --mode live

    # 3. Đủ 7 hệ trên dev với bản prompt đã chọn (ví dụ b2)
    & $PY -m ontomas run --corpus $C --split dev --prompt b2 --mode live --max-usd 6 --out out\p2 --yes
    & $PY -m ontomas report --mode live --split dev --out out\p2

    # 4. Khóa cấu hình. Sau bước này mọi thay đổi ở code, luật, prompt, model đều làm khóa mất hiệu lực
    & $PY -m ontomas lock --corpus $C --prompt b2 --out out\p2

    # 5. Tập test: chỉ chạy được khi khóa còn đúng
    #    Mọi model đã chọn, 7 hệ, lượt chuẩn. Sau đó đo độ ổn định: M3 trên mọi model, 6 hệ đối chứng trên 3 model chính
    & $PY -m ontomas run --corpus $C --split test --prompt b2 --mode live --max-usd 20 --out out\p2 --yes
    & $PY -m ontomas run --corpus $C --split test --prompt b2 --mode live --max-usd 20 --out out\p2 --yes --systems M3 --passes all
    & $PY -m ontomas run --corpus $C --split test --prompt b2 --mode live --max-usd 20 --out out\p2 --yes --models gemma,deepseek,glm --passes all

    # 6. Bảng, hình, log theo tên của đặc tả
    & $PY -m ontomas publish --out out\p2 --corpus $C --dest ket_qua

Thêm `--mode mock` để chạy thử mọi bước mà không gọi mạng (lệnh `lock` cần thêm `--allow-mock`). `--replicate 1` gọi lại từ đầu, không dùng cache cũ, để đo model có trả lời giống nhau khi gọi lại không.

### Giáo viên

    & $PY -m ontomas teacher --corpus $C --model gemma --out out\p2 --dest phieu_giao_vien

Mở `http://127.0.0.1:8765` trên cùng máy. T1 đến T4 chấm bài theo lịch 2x2, người kiểm tra trích dẫn dùng mã tự đặt. Khi chấm mù, máy chủ không gửi điểm AI tới trình duyệt. Không ai mở tệp `layer2_key_KHONG_MO.json` trước khi kiểm tra xong. Đưa kết quả lớp 3 vào bảng bằng `publish ... --layer3 phieu_giao_vien\layer3_trials.csv`.

### Phiếu chuyên gia, bản triển khai, gói công bố

    & $PY -m ontomas publish ... --cvi phieu_cvi.csv      # cột: expert_id, ku_id, round, relevance
    & $PY -m ontomas deploy --corpus bai_moi.jsonl --model gemma --prompt b2 --out trien_khai --yes
    & $PY -m ontomas release --dest goi_an_danh.zip --corpus $C --terms "tên trường,tên người"

`deploy` giữ cả band gốc và band đã trừ độ lệch, bài nào máy không chấm được thì luôn chuyển giáo viên. Khi R1 không báo rủi ro đủ số bài cần xem, chỗ còn trống được lấp bằng bài chọn ngẫu nhiên và ghi rõ `mau ngau nhien` ở cột `reason`.

### Lớp kiểm tra R3 (phần bổ sung, không có trong đặc tả)

R3 đếm lỗi bằng LanguageTool 6.8, không dùng AI và không đổi điểm của M3. Bài nào công cụ thấy tốt hơn hẳn so với điểm LR và GRA của AI thì được ưu tiên chuyển giáo viên.

    & $PY -m ontomas r3 --corpus $C --split dev --mode live --out out\dev_b3    # so với R0, R1, R2, lưu thang vào out\r3_dev.json
    & $PY -m ontomas r3 --corpus $C --split test --mode live --out out\test          # dùng thang đã lưu, không học thêm
    & $PY -m ontomas deploy ... --r3 out\r3_dev.json                                  # R1 trước, R3 sau, còn trống mới lấy ngẫu nhiên

- Bài đã đếm lỗi được lưu trong `out\dem_loi.csv` (chỉ có số lỗi và mã băm, không có nội dung bài), nên chạy lại không cần LanguageTool.
- Đếm bài mới thì cần Java 17 trở lên và `pip install language_tool_python`. Lần đầu tải khoảng 260 MB. LanguageTool chạy trên chính máy này, chương trình dừng nếu địa chỉ máy chủ không phải máy này.
- Trọng số ở `rules/r3_weights.json`, học từ bộ [ELLIPSE](https://github.com/scrosseye/ELLIPSE-Corpus) (CC BY 4.0), không dùng điểm người chấm của dự án. Học lại bằng `rules/hoc_r3.py`.
- Một lỗi chỉ được tính khi cả tiếng Anh Mỹ và Anh Anh đều báo. Độ dài bài không được dùng, vì mô tả LR và GRA không chấm độ dài.

### Lệnh `canary`

Chạy đủ 7 hệ, lượt chuẩn, prompt b2, từng bài một. Chương trình soát từng lượt gọi và ngừng gọi API ngay ở lượt có vấn đề. Báo cáo nằm ở `out\canary\giam_sat_<model>.md`, không có nội dung bài và không có khóa. Mã thoát là 0 nếu ổn, 3 nếu đã dừng.

- Lý do dừng và căn cứ của từng lý do nằm trong bảng `STOP` của `ontomas/canary.py`.
- Chưa có căn cứ để đặt ngưỡng thì chỉ ghi chú, ví dụ trích dẫn sai ở lần đầu, bốn tiêu chí cùng một điểm, xếp ngược hai bài cách nhau 3 band.
- Chạy lại cùng lệnh thì tiếp tục từ chỗ dừng, không trả tiền lần nữa cho lượt gọi hợp lệ. Bất thường đã xem và chấp nhận thì thêm `--accept <mã>`.
- Lệnh này không kết luận model chấm đúng hay sai.

## Sửa prompt

Sửa trên trang Prompt của web app. Mỗi lần lưu tạo một bản mới trong `prompts/` (`b3.json`, `b4.json`...), sau đó dùng `--prompt b3` như b1 và b2.

- b1, b2 và các bản đã lưu không bị ghi đè. Sửa tay vào tệp thì bản đó không chạy được nữa, vì chữ ký không còn khớp.
- Không lưu được nếu thiếu chỗ trống như `{rubric}`, thiếu tên cờ của Tầng 1, hoặc có tên trường chứa điểm người chấm. Thang điểm và câu chống lệnh nằm trong bài không sửa được.
- Mỗi thư mục kết quả giữ `prompt_<tên>.json`, là nguyên văn prompt đã dùng, và chỉ chứa một bản prompt.
- Khóa cấu hình tính cả nội dung bản prompt được khóa. Lưu thêm bản khác không ảnh hưởng tới khóa.
- Prompt của hai vòng tranh luận và bước chốt điểm trong P2_MATE đã được sửa sau lần chạy thử đầu tiên (thêm bảng mô tả band, bỏ câu chỉ yêu cầu xem lại band thấp). Kết quả P2_MATE có trước đó không gộp được với kết quả mới.

## Kết quả trong thư mục `--out`

- `log_*.csv`: mỗi dòng là một bài, một hệ, một lượt. 37 cột đúng thứ tự của log gốc, thêm 6 cột: token vào, token ra, chế độ, chữ ký dữ liệu, bản prompt, số trích dẫn sai trước khi sửa.
- `cache_*.jsonl`, `spans_*.json`, `audit_cards_*.json`: có trích dẫn từ bài học viên, **không công bố**.
- Trong cache, trường `usage_raw` giữ nguyên số liệu token và chi phí do nhà cung cấp trả về, để đối chiếu với trang hóa đơn.
- Muốn xem chi phí trên Langfuse thì điền hai khóa `LANGFUSE_PUBLIC_KEY` và `LANGFUSE_SECRET_KEY` trong `.env`. Để trống thì phần này tắt. Nó chỉ gửi số token, chi phí, tên model, tên bước, lượt chạy và thời gian. Prompt, bài viết, câu trả lời và mã bài không được gửi. Lỗi của Langfuse không làm dừng lần chạy và không đổi điểm.
- `errors_*.csv`, `bao_cao_*.md`.
- Có model trả lời xong rồi không dừng, chạy tới hết giới hạn 4.096 token. Khi đó chương trình giữ phần đã hoàn chỉnh, bỏ phần tử đang viết dở, ghi trường `cut` vào cache và báo ở cuối lượt chạy. Nếu thiếu một trường bắt buộc, chương trình gọi lại một lần với cùng nội dung và thêm câu `AGAIN` trong `llm.py`, chỉ nhắc cách viết JSON và không nói gì về cách chấm. Lượt đó có trường `again`. Vẫn hỏng thì tính là lỗi. Căn cứ: trên dev, cả 3 lần gọi lại y nguyên đều lặp lại lỗi.
- Trích dẫn rỗng ở Tầng 1 bị bỏ luôn, không gọi model để sửa. Bài nào Tầng 1 không trích được câu nào thì chương trình báo ở cuối lượt chạy.

## Phần nào theo đặc tả, phần nào tự soạn

| Phần | Nguồn |
|---|---|
| Luồng 4 tầng, 7 hệ và số lượt gọi, 6 lượt chạy, làm tròn band, thẻ 15 trường, R0, R1, R2, phiếu 12 cột và 19 cột, lịch 2x2 | Đặc tả |
| M0 lấy 7 mẫu và trung vị | `empirical_spec.json`, D06 |
| Công thức thống kê | Đặc tả, kiểm bằng cách tính lại bảng gốc từ log gốc (`tests/test_reference.py`) |
| KU-TR-01, KU-TR-03, KU-CC-01 | Đặc tả nêu nội dung |
| KU-CC-02, KU-LR-01, KU-LR-03, KU-GRA-01, KU-GRA-03 | Đặc tả chỉ nêu tên cờ, cách gán cờ cho mã là suy đoán |
| KU-TR-02, KU-CC-03, KU-LR-02, KU-GRA-02 | Tự soạn, cần chuyên gia duyệt |
| 3 trong 21 lớp OWL (RubricKnowledgeUnit, DescriptorViolation, EvidenceAuditCard) | Tự đặt, đặc tả không liệt kê đủ tên |
| Prompt b1 | Tự soạn |
| Prompt b2 | Mô tả band và cờ diễn đạt lại theo bản IELTS công khai 05/2023, phần còn lại tự soạn. Cần chuyên gia duyệt |
| Prompt b3, b4... | Do người dùng sửa trên web, xem mục Sửa prompt |
| P1_AutoSCORE, P2_MATE | Dựng theo lịch gọi trong đặc tả, chưa đối chiếu với bài báo gốc của hai phương pháp |
| Tỷ lệ giáo viên sửa đúng, sửa nhầm ở lớp 3 | Đặc tả chỉ nêu tên. Ở đây "AI sai" là lệch từ 1.0 band, "sửa đúng" là gần điểm chuẩn hơn AI, "sửa nhầm" là xa hơn |
| R3 và lệnh `r3` | Phần bổ sung, báo cáo riêng, không vào bảng RQ3 |
| Hiệu chỉnh độ lệch, khóa cấu hình, lệnh `deploy` | Phần mở rộng, nằm ngoài kết quả chính (`tables/extension.json`) |

## Khác đặc tả

- **KU-CC-01 bị bỏ qua khi dữ liệu mất ngắt đoạn** (bản v1), và prompt báo cho model không trừ điểm vì lý do này. Với v2, luật tự bật lại.
- **Luật được soát cho cả hệ đối chứng bằng bằng chứng Tầng 1 của M3**, vì các hệ đó không tự xuất cờ. Khi so tỷ lệ vi phạm luật, cần nêu điều này. Chạy M3 trước hoặc cùng lúc.
- **Hiệu ứng ngẫu nhiên của đề bị bỏ trong MixedLM** khi mỗi đề là một loại đề riêng. Với 4 đề hiện có, hai yếu tố này trùng nhau nên không tách được. Hệ số của hệ và của model không đổi.
- **AURC chia đều các bài đồng hạng**, không phụ thuộc thứ tự dòng, nên R0 và R1 lệch nhẹ so với bảng gốc.
- **Header `X-Data-Retention: zero` có được gửi**, nhưng chưa thấy tài liệu nào của nhà cung cấp xác nhận nó có tác dụng.
- Model nào không đặt được nhiệt độ thì M0 của model đó báo cáo riêng, không gộp vào phép so sánh chung.

## Chưa có

- Bộ phụ trợ ELLIPSE và DREsS_New cho phân tích độ lệch từ 2 band: chưa có dữ liệu. Hàm `evaluate.halo(threshold=2)` đã sẵn.
- Gói công bố của đặc tả gồm 10 tệp nhưng không nêu tên tệp. Gói ở đây gồm code, luật, lược đồ và tệp cấu hình.

`models.json` chứa tên model, giá và tham số. Ba model đang dùng đều gọi qua DeepInfra. Thêm hoặc sửa model ở trang Cài đặt của web app.
