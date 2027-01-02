# Dreamina Controller

Phần mềm Desktop (Windows 10/11) điều phối tạo **Video AI** và **Ảnh AI** hàng loạt thông qua backend chính thức **Dreamina Canvas CLI** (`dreamina-canvas.exe`).

Ứng dụng có **2 màn hình studio độc lập** (`Video Studio` và `Image Studio`), tự động lấy toàn bộ model, tỷ lệ khung hình, độ phân giải, chất lượng (`quality`), nền (`background`) và quyền gói tài khoản (`Free` / `Pro` / `Maestro` / `Ultra`...) trực tiếp từ tài khoản Dreamina đang đăng nhập.

Ứng dụng giúp bạn nạp hàng chục/hàng trăm prompt (từ TXT, CSV, JSON), tự động đưa vào hàng đợi theo giới hạn đồng thời, theo dõi tiến trình, tự động tải về, kiểm tra tính toàn vẹn (`ffprobe` / định dạng ảnh) và đặt tên file chuẩn theo thứ tự cảnh (`scene_001.mp4` hoặc `scene_001.png`, ...).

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

### Cách A: Tải và chạy bản đóng gói độc lập trên Windows (`.exe`) — Khuyên dùng cho người dùng cuối

Bạn **không cần cài Python hay thư viện lập trình**. Chỉ cần làm theo 3 bước:

1. **Cài Dreamina Canvas CLI** (theo [Bước 1 ở mục 2](#bước-1-cài-đặt-dreamina-canvas-cli-windows-bản-native--không-cần-wsl)) — bắt buộc vì đây là backend thực thi lệnh tạo ảnh/video. *(Có thể đăng nhập ngay trong giao diện app ở màn hình `Tổng quan` / `Cài đặt` hoặc qua `dreamina-canvas auth login`).*
2. **Tải file `DreaminaController.exe`** từ mục **Releases** trên GitHub:
   - Truy cập: https://github.com/Phantuan2004/tool-dreamina-seedance/releases
   - Chọn phiên bản mới nhất (ví dụ `v1.0.0`) và tải file **`DreaminaController.exe`** về máy.
3. **Chạy trực tiếp**:
   - Nhấp đúp vào `DreaminaController.exe` (file đơn độc lập, không cần giải nén hay giữ thư mục đi kèm, ẩn cửa sổ dòng lệnh).
   - *Lưu ý Windows SmartScreen:* Lần đầu mở file `.exe` chưa ký số, nếu Windows hiện cảnh báo *"Windows protected your PC"*, hãy bấm **More info** → **Run anyway**.
   - Lần đầu mở, phần mềm sẽ tự dò `dreamina-canvas.exe`. Nếu chưa nhận diện được, vào **Cài đặt (Settings)** → chọn thủ công file `dreamina-canvas.exe` (thường nằm ở `%USERPROFILE%\bin\dreamina-canvas.exe`) và bấm **Đăng nhập (Sign In)**.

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

Ứng dụng có **5 màn hình** ở thanh điều hướng bên trái (trong đó `Video Studio` và `Image Studio` là 2 màn hình tách biệt hoàn toàn):

### Màn hình 1: `Dashboard` (Tổng quan)
- Hiển thị trạng thái kết nối `Dreamina CLI Connection`, trạng thái đăng nhập `Authentication Status`, tên tài khoản, gói tài khoản (`ultra`, `maestro`, ...) và số credit còn lại.
- Hỗ trợ nút **`Sign In`** (mở hộp thoại ủy quyền OAuth chính thức trên trình duyệt, tự chờ xác nhận) và **`Sign Out`** ngay trên giao diện.
- Hiển thị bộ đếm toàn cục: `Total Projects`, `Total Scenes`, `Completed`, `Processing`, `Pending`, `Failed / Unknown`, `Downloaded (Verified)`.
- Danh sách `Projects` (có gắn nhãn `[Video]` hoặc `[Image]`): nhấp đúp (**double-click**) để mở thẳng vào đúng `Video Studio` hoặc `Image Studio`.

### Màn hình 2: `Video Studio` (Tạo Video độc lập)
- Chỉ hiển thị và quản lý các project tạo Video.
- Nạp trực tiếp toàn bộ model video khả dụng của tài khoản đang đăng nhập (`model ls --type video`), ưu tiên nhóm Seedance (`seedance_2.6`, `seedance_2.6_flash`, `seedance_2.5`, `seedance_2.0`, ...) cùng các model video khác trên tài khoản, và hiển thị huy hiệu **`Plan: <GÓI TÀI KHOẢN>`** (ví dụ `Plan: ULTRA`).
- Cấu hình tự động cập nhật theo model + mode (`t2v`, `first_last_frame`, `m2v`): `Aspect Ratio`, `Resolution` (đánh dấu `[VIP]` theo spec của CLI), `Duration`, `Count`, `Reference Images` và `Credit Ceiling`.

### Màn hình 3: `Image Studio` (Tạo Ảnh độc lập)
- Chỉ hiển thị và quản lý các project tạo Ảnh.
- Nạp trực tiếp toàn bộ model ảnh khả dụng của tài khoản đang đăng nhập (`model ls --type image`), ví dụ `Seedream 5.5`, `Seedream 5.0 Pro/Flash/Lite`, `Nano Banana 3 / 2.1 / Pro`, `GPT Image 2.6 / 2.5 / 2`.
- Tự động bật/ẩn đúng các tham số mà model được chọn thực sự hỗ trợ: `Mode` (`t2i`, `i2i`), `Aspect Ratio` (khung hình), `Resolution` (`1K`, `1.5K`, `2K`, `3K`, `4K`, `8K`), `Quality` (`low`, `medium`, `high`, `xhigh`, `max`), `Background` (`auto`, `opaque`, `transparent`), `Count`, `Reference Images` và `Credit Ceiling`.
- Ảnh tải về được xác minh định dạng (`.png`, `.jpg`, `.webp`, ...) và lưu thành `scene_001.png`, `scene_002.png`, ...

> **Mẹo dùng chung cho cả 2 Studio:** Bấm `Refresh CLI Models` nếu bạn vừa đổi tài khoản hoặc nâng cấp gói trên web để nạp lại cấu hình mới nhất từ server (`--refresh`).

### Màn hình 4: `Generation Monitor` (Theo dõi & Xử lý sự cố)
- Theo dõi cả job `[VID]` và `[IMG]` theo thời gian thực (`PENDING` → `SUBMITTING` → `PROCESSING` → `COMPLETED` → `DOWNLOADING` → `VERIFIED`).
- Bộ lọc theo `Project` và `Status`, điều khiển `Start Queue` / `Pause` / `Resume`, `Open Output Folder`, `View Error Detail`, `Retry Selected`, `Re-download Selected`, `Reconcile UNKNOWN`.

### Màn hình 5: `Settings` (Cài đặt)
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

### Đóng gói Windows Executable độc lập (`--onefile`) bằng PyInstaller

```powershell
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean DreaminaController.spec
```

Kết quả build là 1 file thực thi độc lập duy nhất tại `dist\DreaminaController.exe` (đã cấu hình `console=False` để ẩn cửa sổ dòng lệnh).

---

## 8. Tài liệu tham khảo trong dự án

- [Đặc tả hợp đồng Dreamina CLI](docs/DREAMINA_CLI_CONTRACT.md)
- [Báo cáo khảo sát CLI (Milestone 1)](docs/CLI_DISCOVERY_REPORT.md)
- [Kiến trúc phần mềm & State Machine](docs/ARCHITECTURE.md)
