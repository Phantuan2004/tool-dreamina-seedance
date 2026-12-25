# Dreamina Controller

Phần mềm Desktop (Windows 10/11) điều phối tạo video hàng loạt bằng các model **Seedance** thông qua backend chính thức **Dreamina Canvas CLI** (`dreamina-canvas.exe`).

Ứng dụng giúp bạn nạp hàng chục/hàng trăm prompt (từ TXT, CSV, JSON), tự động đưa vào hàng đợi theo giới hạn đồng thời, theo dõi tiến trình tạo video, tự động tải về, kiểm tra tính toàn vẹn bằng `ffprobe` và đặt tên file chuẩn theo thứ tự cảnh (`scene_001.mp4`, `scene_002.mp4`, ...) — hoàn toàn không cần thao tác tay từng prompt trên trình duyệt.

---

## Mục lục

1. [Tính năng chính](#1-tính-năng-chính)
2. [Yêu cầu hệ thống & Cài đặt ban đầu (cho người mới)](#2-yêu-cầu-hệ-thống--cài-đặt-ban-đầu-cho-người-mới)
3. [Cách chạy ứng dụng](#3-cách-chạy-ứng-dụng)
4. [Hướng dẫn sử dụng từng màn hình](#4-hướng-dẫn-sử-dụng-từng-màn-hình)
5. [Định dạng file Import Prompt (TXT / CSV / JSON)](#5-định-dạng-file-import-prompt-txt--csv--json)
6. [Quy tắc an toàn, Recovery & Xử lý lỗi thường gặp](#6-quy-tắc-an-toàn-recovery--xử-lý-lỗi-thường-gặp)
7. [Dành cho Developer: Kiểm thử & Đóng gói `.exe`](#7-dành-cho-developer-kiểm-thử--đóng-gói-exe)
8. [Tài liệu tham khảo trong dự án](#8-tài-liệu-tham-khảo-trong-dự-án)

---

## 1. Tính năng chính

- **Tích hợp Dreamina Canvas CLI (`dreamina-canvas.exe` v1.5.2+)**:
  - Tự động dò tìm `dreamina-canvas.exe` trong `PATH` hoặc `%USERPROFILE%\bin`, hoặc cho phép chọn đường dẫn thủ công.
  - Tự động đọc danh sách model Seedance và thông số thực tế từ CLI (`model ls --type video`), không hiển thị tùy chọn giả.
  - Tuân thủ quy trình đăng nhập OAuth chính thức của CLI (không can thiệp cookie/token trình duyệt).
- **Quản lý Project & Prompt hàng loạt**:
  - Tạo, đổi tên, xóa project; mỗi project tự động gắn với một Dreamina Canvas (`projectId` và link `webUrl`).
  - Import danh sách cảnh từ `.txt`, `.csv`, `.json`; thêm/xóa/chỉnh sửa prompt và thông số trước khi chạy.
- **Hàng đợi & Khôi phục sau sự cố (Batch Scheduler & Recovery)**:
  - Giới hạn số job chạy đồng thời (mặc định `1`, cấu hình được từ `1..10`) và chu kỳ kiểm tra trạng thái (mặc định `6s`).
  - Hỗ trợ Tạm dừng (`Pause`), Tiếp tục (`Resume`), Chạy lại (`Retry`) không tạo job trùng.
  - Nếu tắt app hoặc mất kết nối khi đang gửi lệnh (`SUBMITTING`), app chuyển job sang `UNKNOWN` và tự đối soát read-only bằng `Task ID` khi mở lại.
- **Tải video, Xác minh FFprobe & Sắp xếp file**:
  - Kiểm tra tồn tại file, kích thước byte, mã băm `SHA-256` và metadata video/duration qua `ffprobe`.
  - Lưu file theo đúng số cảnh (`scene_001.mp4`, `scene_002.mp4`, ...) dù các cảnh hoàn thành không theo thứ tự.
  - Không ghi đè file sẵn có nếu chưa xác minh đúng asset thuộc về job đó.

---

## 2. Yêu cầu hệ thống & Cài đặt ban đầu (cho người mới)

### Bước 1: Cài đặt Dreamina Canvas CLI (Windows bản native — không cần WSL)

Mở **PowerShell** và chạy lệnh cài đặt chính thức từ Dreamina:

```powershell
irm https://dreamina.capcut.com/canvas-cli/install.ps1 | iex
```

Sau khi cài xong, **mở một cửa sổ PowerShell mới** và kiểm tra phiên bản:

```powershell
dreamina-canvas --format json version
```

### Bước 2: Đăng nhập tài khoản Dreamina

Chạy lệnh sau trong terminal để mở trang xác thực chính thức trên trình duyệt:

```powershell
dreamina-canvas auth login
```

Đăng nhập và xác nhận ủy quyền trên trình duyệt. Kiểm tra lại trạng thái tài khoản & số credit:

```powershell
dreamina-canvas auth account --format json
```

### Bước 3: Cài FFprobe (khuyên dùng)

`ffprobe.exe` (nằm trong bộ FFmpeg Windows) giúp phần mềm kiểm tra kỹ stream video (`h264`, độ phân giải, thời lượng > 0) sau khi tải về để phát hiện file lỗi hoặc tải thiếu.
- Tải FFmpeg build cho Windows, giải nén và thêm thư mục `bin\` (chứa `ffprobe.exe`) vào biến môi trường `PATH`.
- Nếu chưa cài `ffprobe`, phần mềm vẫn kiểm tra kích thước file, `SHA-256` và header MP4 (`ftyp`), nhưng độ tin cậy kiểm tra media sẽ thấp hơn.

### Bước 4: Python (chỉ cần nếu chạy từ mã nguồn)

- Khuyến nghị **Python 3.11 hoặc 3.12** (đã kiểm thử ổn định với Python `3.12.14` và `PyQt6 6.12.1`).
- Nếu chỉ dùng file đóng gói `DreaminaController.exe`, bạn **không cần cài Python**.

---

## 3. Cách chạy ứng dụng

### Cách A: Chạy trực tiếp bản đóng gói Windows (`.exe`)

Nếu đã có thư mục build `dist\DreaminaController\`, chỉ cần mở file:

```text
dist\DreaminaController\DreaminaController.exe
```

*(Lưu ý: Giữ nguyên toàn bộ thư mục `dist\DreaminaController\` đi kèm `.exe`, không tách riêng file `.exe` ra ngoài.)*

### Cách B: Cài đặt & chạy từ mã nguồn (Source code)

Khuyến nghị dùng `uv` để tạo môi trường ảo `.venv` tách biệt:

```powershell
# 1. Tạo virtualenv Python 3.12
uv venv .venv --python 3.12

# 2. Cài thư viện (PyQt6, PyInstaller)
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt

# 3. Khởi chạy ứng dụng Desktop
.\.venv\Scripts\python.exe -m dreamina_controller.app
```

*(Nếu không dùng `uv`, có thể tạo venv bằng `python -m venv .venv` rồi chạy `.\.venv\Scripts\pip.exe install -r requirements.txt`.)*

---

## 4. Hướng dẫn sử dụng từng màn hình

Ứng dụng có 4 màn hình chính ở thanh điều hướng bên trái:

### Màn hình 1: `Dashboard` (Tổng quan)
- Hiển thị trạng thái kết nối `Dreamina CLI Connection` (đã tìm thấy binary, phiên bản, sẵn sàng Seedance), trạng thái đăng nhập `Authentication Status`, tên tài khoản và số credit còn lại.
- Hỗ trợ nút **`Sign In`** (mở hộp thoại ủy quyền OAuth chính thức trên trình duyệt, tự chờ xác nhận) và **`Sign Out`** ngay trên giao diện, không cần gõ lệnh terminal.
- Hiển thị bộ đếm toàn cục: `Total Projects`, `Total Scenes`, `Completed`, `Processing`, `Pending`, `Failed / Unknown`, `Downloaded (Verified)`.
- Danh sách `Projects`: nhấp đúp (**double-click**) vào một project để mở nhanh trong `Project Editor`.
- Bấm `Refresh Status` để kiểm tra lại kết nối CLI và số dư tài khoản mới nhất.

### Màn hình 2: `Project Editor` (Soạn thảo Project & Prompt)
Quy trình làm việc chuẩn cho một video nhiều cảnh:
1. **Tạo Project:** Bấm `New Project`, nhập tên project và chọn thư mục lưu video xuất ra (khuyến nghị chọn thư mục ngoài OneDrive để tránh đồng bộ khóa file).
2. **Nạp danh sách cảnh:**
   - Bấm `Import Prompts (TXT/CSV/JSON)` để nạp hàng loạt prompt từ file, **hoặc**
   - Bấm `Add Scene` để thêm từng cảnh thủ công.
3. **Chỉnh sửa từng cảnh & cấu hình Seedance:**
   - Chọn một dòng trong bảng bên trái để sửa `Prompt` ở khung bên phải.
   - Chọn `Model` (nạp trực tiếp từ CLI: `seedance_2.0`, `seedance_2.0_fast`, `seedance_2.0_mini`, `seedance_2.5`, `seedance_2.5_draft`, `seedance_2.5_flash`, `seedance_pro_fast`), `Mode` (`t2v`, `first_last_frame`, `m2v`), `Aspect Ratio`, `Resolution`, `Duration`.
   - **`Credit Ceiling`:** Để `0` (`Auto (--yes)`) nếu muốn chạy tự động theo báo giá CLI; hoặc đặt số credit tối đa cho phép cho mỗi cảnh để tránh vượt ngân sách.
   - **Ảnh tham chiếu (`Reference Images`):** Khi chọn mode `first_last_frame` (1 ảnh đầu hoặc 2 ảnh đầu-cuối) hoặc `m2v`, bấm `Add Image...` để chọn file ảnh local. *(Mode `t2v` không nhận ảnh tham chiếu.)*
   - Bấm `Save Scene` để lưu cảnh đang chọn, hoặc `Apply Settings to Pending` để áp dụng nhanh cấu hình đang chọn cho toàn bộ cảnh đang ở trạng thái `PENDING`.
4. **Chạy tạo video hàng loạt:** Bấm `Start Batch Generation`. Ứng dụng sẽ chuyển sang màn hình `Generation Monitor` và xử lý tuần tự theo `Concurrency Limit`.
5. *(Tùy chọn)* Sau khi project đã chạy ít nhất 1 lần, nút `Open Canvas Web` sẽ sáng lên để bạn mở trực tiếp Canvas chứa các video trên trình duyệt Dreamina.

### Màn hình 3: `Generation Monitor` (Theo dõi & Xử lý sự cố)
- Xem trạng thái từng cảnh theo thời gian thực (`PENDING` → `SUBMITTING` → `PROCESSING` → `COMPLETED` → `DOWNLOADING` → `VERIFIED`).
- Bộ lọc theo `Project` và `Status`.
- Điều khiển hàng đợi:
  - `Start Queue` / `Pause` / `Resume` *(Pause chỉ dừng gửi thêm cảnh `PENDING` mới, các cảnh đang `PROCESSING` vẫn tiếp tục được theo dõi và tải về bình thường).*
  - `Open Output Folder`: Mở nhanh thư mục chứa `scene_001.mp4`, `scene_002.mp4`, ...
- Xử lý lỗi theo từng cảnh được chọn:
  - `View Error Detail`: Xem thông báo lỗi chi tiết, `Task ID`, `Node ID`, `Resource ID`.
  - `Retry Selected`: Chạy lại cảnh `FAILED` (nếu đã tạo xong video nhưng chỉ lỗi tải về, app sẽ tự chuyển sang tải lại mà **không tạo lại video / không tốn thêm credit**).
  - `Re-download Selected`: Tải và kiểm tra lại file cho job đã có `Resource ID`.
  - `Reconcile UNKNOWN`: Đối soát trạng thái thực tế trên server cho job `UNKNOWN` bằng `Task ID` cũ.
  - `Manual Reset UNKNOWN -> PENDING`: Chỉ dùng sau khi bạn đã tự kiểm tra trên `Open Canvas Web` và chắc chắn cảnh đó chưa được tạo trên server.

### Màn hình 4: `Settings` (Cài đặt)
- `Dreamina CLI Path`: Đường dẫn tới `dreamina-canvas.exe` (có nút `Auto-Detect`, `Test Connection`, **`Sign In`** và **`Sign Out`**).
- `Concurrency Limit`: Số job chạy song song tối đa (mặc định `1` để an toàn credit/rate limit).
- `Polling Interval`: Thời gian giữa các lần hỏi trạng thái CLI (mặc định `6s`, tối thiểu `5s`).
- `CLI Timeout`: Thời gian chờ tối đa cho mỗi lệnh CLI (mặc định `120s`).
- `Default Download Directory`: Thư mục gốc gợi ý khi tạo project mới.
- `Logging`: Chọn mức log (`INFO`, `DEBUG`, `WARNING`, `ERROR`) và nút `Open Logs Folder` để mở thư mục log khi cần gửi hỗ trợ.
- Bấm `Save Settings` để lưu cấu hình vào SQLite và áp dụng ngay.

---

## 5. Định dạng file Import Prompt (TXT / CSV / JSON)

### 5.1. File `.txt`
Hỗ trợ 2 bố cục linh hoạt:

- **Bố cục phân cảnh nhiều dòng (khuyên dùng):** Các mục trong cùng một phân cảnh viết liền dòng nhau, mỗi phân cảnh bắt đầu bằng `Scene <số>:` và cách nhau ít nhất 1 dòng trống:

```text
Scene 1: Khung cảnh rừng tre buổi sáng
Mục a: Nhân vật chú khỉ con lông nâu
Mục b: Góc máy trung cảnh, ánh nắng nhẹ

Scene 2: Chú khỉ trèo cây
Mục a: Chuyển động nhanh, theo dõi từ dưới lên
Mục b: Độ phân giải nét, màu tự nhiên
```

- **Bố cục 1 dòng / 1 cảnh:** Nếu không có dòng trống ngăn cách (và mỗi dòng là 1 prompt riêng hoặc có tiền tố `Scene <số>:`), mỗi dòng sẽ được tính là một cảnh độc lập:

```text
A cute monkey walking in a sunlit bamboo forest
A monkey climbing a tall green tree
```

### 5.2. File `.csv`
Bắt buộc có cột `prompt`. Các cột tùy chọn: `scene_number` (hoặc `scene`), `model`, `mode`, `ratio`, `resolution`, `duration`, `count`, `reference_images` (nhiều ảnh ngăn cách bằng dấu `;`), `credit_ceiling`.

```csv
scene_number,prompt,model,mode,ratio,resolution,duration,credit_ceiling
1,"A cute monkey walking in the forest",seedance_2.0_fast,t2v,16:9,720p,5,0
2,"A monkey climbing a tree",seedance_2.5,t2v,16:9,1080p,8,100
```

### 5.3. File `.json`
Hỗ trợ dạng mảng JSON `[...]` hoặc object có key `"scenes": [...]`:

```json
{
  "scenes": [
    {
      "scene_number": 1,
      "prompt": "A cute monkey walking in the forest",
      "model": "seedance_2.0_fast",
      "settings": {
        "mode": "t2v",
        "ratio": "16:9",
        "resolution": "720p",
        "duration": 5
      }
    },
    "A monkey sleeping under a tree"
  ]
}
```

---

## 6. Quy tắc an toàn, Recovery & Xử lý lỗi thường gặp

- **Dữ liệu cục bộ lưu ở đâu?**
  SQLite DB (`dreamina_controller.db`) và file log (`logs\dreamina_controller.log`) mặc định nằm tại `%LOCALAPPDATA%\DreaminaController\` (tách khỏi OneDrive để tránh xung đột khóa file).
- **Trạng thái `UNKNOWN` nghĩa là gì?**
  Xảy ra khi app bị tắt đột ngột hoặc mất mạng ngay lúc đang gửi lệnh (`SUBMITTING`). Để chống tốn tiền 2 lần, phần mềm **không bao giờ tự gửi lại job `UNKNOWN`**. Khi mở lại app, `RecoveryService` sẽ tự gọi `operation status` bằng `Task ID` cũ để khôi phục. Nếu server trả `absent`, app giữ nguyên `UNKNOWN` để bạn kiểm tra trên Dreamina Web trước khi bấm `Manual Reset UNKNOWN -> PENDING`.
- **Không thấy video trong "Generate History" trên web Dreamina?**
  `dreamina-canvas` làm việc theo **AI Canvas**. Video của bạn nằm trong project Canvas tương ứng — hãy bấm nút `Open Canvas Web` trong `Project Editor` để xem trực tiếp.
- **Lỗi `Authentication is required` (exit `11`):**
  Phiên đăng nhập CLI đã hết hạn hoặc chưa đăng nhập. Mở terminal chạy lại `dreamina-canvas auth login` rồi bấm `Refresh Status` trên `Dashboard`.
- **Lỗi `Credit approval required` (exit `10`):**
  Cấu hình cảnh vượt mức `Credit Ceiling` bạn đặt. Tăng `Credit Ceiling` hoặc đặt `0` (`Auto (--yes)`) trong `Project Editor`, sau đó bấm `Retry Selected`.

---

## 7. Dành cho Developer: Kiểm thử & Đóng gói `.exe`

### Chạy toàn bộ Unit & Integration Test (0 credit)

Toàn bộ bộ test (M1–M5) sử dụng mock `DreaminaAdapter`, an toàn chạy lại bất kỳ lúc nào mà không tiêu tốn credit:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

> **Lưu ý:** `tests/test_m5_ui_and_integration.py` mặc định đặt `QT_QPA_PLATFORM=offscreen` để chạy headless. Nếu muốn test với cửa sổ hiển thị thật trên Windows, đặt `$env:QT_QPA_PLATFORM = "windows"` trước khi chạy.

### Đóng gói Windows Executable bằng PyInstaller

```powershell
.\.venv\Scripts\pyinstaller.exe --noconfirm DreaminaController.spec
```

Kết quả build nằm tại `dist\DreaminaController\DreaminaController.exe`.

---

## 8. Tài liệu tham khảo trong dự án

- [Đặc tả hợp đồng Dreamina CLI](docs/DREAMINA_CLI_CONTRACT.md)
- [Báo cáo khảo sát CLI (Milestone 1)](docs/CLI_DISCOVERY_REPORT.md)
- [Kiến trúc phần mềm & State Machine](docs/ARCHITECTURE.md)
