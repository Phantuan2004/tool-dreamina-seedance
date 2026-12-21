# CLI DISCOVERY REPORT – MILESTONE 1

Ngày khảo sát: 2026-12-16
Môi trường: Windows (native AMD64, PowerShell 5.1), không sử dụng WSL.

---

## 1. Tóm tắt kết quả khảo sát môi trường

| Thành phần | Kết quả thực tế |
|---|---|
| Dreamina CLI binary | `C:\Users\Tuan Izi\bin\dreamina-canvas.exe` (`v1.5.2`, build `2026-12-03T11:45:25Z`) |
| Tài liệu skill đi kèm | `C:\Users\Tuan Izi\.agents\skills\dreamina-canvas-cli\SKILL.md` và `references/*.md` |
| Trạng thái xác thực | Đã đăng nhập qua OAuth Device Flow (`authMode: "oauth"`, `credentialStorage: "keyring"`, `loggedIn: true`, hết hạn `2027-02-14`) |
| Tài khoản test | `userId: 7442674774754919440`, `isVip: true`, `vipLevel: "maestro"`, `availableCredits: 18095` |
| Python | `Python 3.14.10` (`uv.exe` có sẵn tại `C:\Users\Tuan Izi\.local\bin\uv.exe`) |
| FFprobe / FFmpeg | Đã có sẵn trong `PATH` (`ffprobe.exe`, `ffmpeg.exe`) |

---

## 2. Phát hiện quan trọng về Dreamina CLI (`dreamina-canvas`)

1. **Tên executable & định dạng dữ liệu**:
   - Tên lệnh thực tế là `dreamina-canvas` (không phải `dreamina`), hỗ trợ `--format json --non-interactive` cho mọi lệnh, output theo `schemaVersion: "2"`.
   - Có lệnh `dreamina-canvas schema <subcommand> --format json` tự mô tả hợp đồng JSON cho từng lệnh.

2. **7 Model Seedance thực tế CLI hỗ trợ**:
   - `seedance_2.0` (`Dreamina Seedance 2.0`) — `480p/720p/1080p/4K`, `4..15s`, `t2v`, `first_last_frame`, `m2v`
   - `seedance_2.0_fast` (`Dreamina Seedance 2.0 Fast`) — `480p/720p`, `4..15s`, `t2v`, `first_last_frame`, `m2v`
   - `seedance_2.0_mini` (`Dreamina Seedance 2.0 Mini`) — `480p/720p`, `4..15s`, `t2v`, `first_last_frame`, `m2v`
   - `seedance_2.5` (`Dreamina Seedance 2.5`) — `480p/720p/1080p/4k`, `4..30s`, `t2v`, `first_last_frame`, `m2v`
   - `seedance_2.5_draft` (`Dreamina Seedance 2.5 Draft`) — `480p`, `4..30s`, `t2v`, `first_last_frame`, `m2v`
   - `seedance_2.5_flash` (`Dreamina Seedance 2.5 Flash`) — `480p/720p`, `4..30s`, `t2v`, `first_last_frame`, `m2v`
   - `seedance_pro_fast` (`Dreamina Seedance 1.0 Fast`) — `720p/1080p`, `5..10s`, `t2v`, `first_last_frame`

   *Lưu ý phát hiện:* Có sự khác biệt nhỏ về chữ hoa/thường trong `resolution` giữa các model (ví dụ `seedance_2.0` dùng `"4K"`, còn `seedance_2.5` dùng `"4k"`, `seedance_pro_fast` dùng `"720p"/"1080p"`). Adapter **bắt buộc** đọc danh sách capability động từ `model ls --type video --format json` thay vì hardcode enum.

3. **Cơ chế Idempotency & Recovery khớp hoàn toàn với yêu cầu bài toán**:
   - `node create video --run` và `node run` cho phép client truyền vào `--submit-id <UUID>` và `--node-id <node_id>` (hoặc `--submit-id` tự sinh).
   - Khi phần mềm tạo UUID `submit_id` và ghi vào SQLite ở trạng thái `SUBMITTING` **trước khi** gọi `dreamina-canvas`, nếu ứng dụng crash giữa chừng, khi khởi động lại app vẫn dùng chính `submit_id` + `project_id` đó để gọi `operation status <submitId> --project-id <projectId> --format json` đối soát mà **không gửi trùng job**.
   - Nếu `operation status` trả về `submission.state == "absent"`, theo quy tắc CLI cũng **không tự động gửi lại** mà phải đánh dấu `UNKNOWN` để người dùng kiểm tra canvas/credit trước khi xử lý.

4. **Cơ chế Upload ảnh tham chiếu**:
   - CLI không nhận đường dẫn file ảnh trực tiếp trong `--ref`.
   - Quy trình bắt buộc: `resource upload --project-id <pid> --file <path> --type image` → nhận `resourceId` → truyền `--ref res:<resourceId>` vào `node create video`.

5. **Kiến trúc Canvas bắt buộc**:
   - Mọi generation job trong `dreamina-canvas` đều phải thuộc về một `projectId` (Canvas UUID).
   - Thiết kế đề xuất: Bảng `projects` trong SQLite lưu thêm cột `dreamina_project_id` (tạo qua `canvas create` khi tạo project hoặc liên kết canvas hiện có). Không dựa vào `canvas current` toàn cục của CLI để tránh xung đột khi mở nhiều project.

---

## 3. Rủi ro & Giới hạn đã phát hiện

1. **Chu kỳ tạo → poll → tải video đã kiểm chứng live; các nhánh lỗi server chưa kích hoạt thật**:
   - Đã chạy thành công 1 video Seedance thật để xác minh chuỗi runtime của `submission.state` (`"accepted"`), `operation status` (`"running"` → `"succeeded"`), `resources[].state` (`"running"` → `"succeeded"`), và `resource download` (lưu ý `contentType` có thể bị lược bỏ trong response thực tế).
   - Các nhánh lỗi hiếm (credit gate `exit 10`, lỗi render `failed` trên server, mất mạng giữa chừng) được kiểm thử bằng mock theo `schema` và tài liệu đi kèm (`references/*.md`).
2. **Xác nhận Credit (Exit code `10`)**:
   - Với `node create video --run` trong `--non-interactive`, nếu server yêu cầu xác nhận chi phí, CLI trả exit `10` (`error.code: 40018`) kèm `creditConfirmation.minimumCreditCeiling` và `partialData.items[0]`.
   - Trong batch automation, cần tách bước `node create` (save) → `node quote` (hiển thị tổng chi phí ước tính cho user duyệt 1 lần trước khi chạy batch) → `node confirm` hoặc truyền `--credit-ceiling` phù hợp khi chạy.
3. **Không có API hủy task đã lên server & không có % tiến độ**:
   - CLI không hỗ trợ hủy video đang render trên server (`CANCELLED` chỉ áp dụng trước khi submit hoặc ngừng theo dõi ở client).
   - CLI không trả về `%` tiến độ.
4. **Workspace trong OneDrive + ký tự tiếng Việt**:
   - Cần cẩn trọng encoding UTF-8 (`PYTHONIOENCODING=utf-8`, `encoding="utf-8"`, `errors="replace"` trong `subprocess.run`) khi truyền prompt tiếng Việt/Unicode trên Windows.
   - Đề xuất mặc định lưu database app ở `%LOCALAPPDATA%\DreaminaController\` (hoặc cấu hình trong Settings) để tránh OneDrive lock file SQLite, và cho phép chọn thư mục output video ngoài OneDrive.

---

## 4. Kiến trúc `DreaminaAdapter` đề xuất cho Milestone 2

Đề xuất giữ nguyên cấu trúc thư mục phân lớp trong spec:
- `adapters/dreamina/detector.py`: Tìm `dreamina-canvas.exe` (`PATH`, `%USERPROFILE%\bin\dreamina-canvas.exe`, hoặc custom path), chạy `version --format json`.
- `adapters/dreamina/process_runner.py`: Wrapper `subprocess.run` với `encoding="utf-8"`, timeout rõ ràng, không dùng `shell=True`, capture `returncode`, `stdout`, `stderr`, map exit code (`0, 1, 2, 10, 11, 13, 20`).
- `adapters/dreamina/output_parser.py`: Parse JSON envelope `schemaVersion == "2"`, trích xuất `data`, `error` (`code`, `message`, `diagnostics`, `reason`, `localStorage`), `creditConfirmation`, `partialData`, `meta.requestId`.
- `adapters/dreamina/capability.py`: Parse `model ls --type video --format json` thành dataclass `VideoModelSpec` / `VideoModeSpec` (lọc các model Seedance, validate ratio/resolution/duration/refs trước khi gọi CLI).
- `adapters/dreamina/adapter.py`: Facade cấp cao cung cấp các phương thức thuần nghiệp vụ:
  - `check_connection() -> ConnectionStatus`
  - `get_account() -> AccountInfo`
  - `list_seedance_models() -> list[VideoModelSpec]`
  - `create_canvas(name: str, project_uuid: str | None = None) -> CanvasInfo`
  - `upload_image(project_id: str, file_path: Path) -> UploadedResource`
  - `save_video_node(...) -> VideoNodeDraft`
  - `quote_nodes(project_id: str, node_ids: list[str]) -> QuoteResult`
  - `submit_video_node(...) -> SubmissionResult` (dùng `--submit-id` truyền trước)
  - `query_operation(project_id: str, submit_id: str) -> OperationStatus`
  - `download_resource(project_id: str, resource_id: str, output_path: Path) -> DownloadResult`

---

## 5. Kết quả chạy PoC Live & Trạng thái Milestone 1

### Kết quả PoC Live (`prototype/poc_seedance.py --mode live`)
- **Canvas tạo mới:** `DreaminaController_M1_PoC` (`projectId: 1d439695-cb1b-4fa1-a8eb-3ef7f8407abb`)
- **Model & cấu hình:** `seedance_2.0_fast`, `t2v`, `16:9`, `480p`, `4s` (`quote.maxCredits: 40`, `confirmationRequired: false`)
- **Node & Task ID:** `nodeId: node_b6ctmfpvyc`, `submitId: 96f67123-aa38-4fcd-aeaf-f67b399e14d9` (giữ nguyên UUID client sinh trước)
- **Vòng đời quan sát thực tế (`operation status`):** `submission.state = "accepted"` → polling `state = "running"` → `state = "succeeded"`, `resources[0].state = "succeeded"`, `submission.state = "completed"`, `resubmittable = false` (tổng thời gian thực thi + tải: ~1m54s).
- **Download & FFprobe:** Tải về `prototype/output/scene_001.mp4` (`4,656,983` bytes, `sha256: 35f2bef0d0096bf10fb5912d1209a779ed3ea20e0e30978a76b77d6fc94db6af`), `ffprobe` xác nhận `h264` (`864x496`) + `aac`, thời lượng `4.096s`. Ghi nhận thực tế `resource download` không trả trường `contentType` dù schema khai báo optional.

### Checklist Milestone 1
- [x] Khảo sát môi trường & cài đặt `dreamina-canvas.exe` v1.5.2.
- [x] Đăng nhập OAuth & kiểm tra `auth account`.
- [x] Khảo sát toàn bộ command, `schema`, và 7 model Seedance.
- [x] Tạo `docs/DREAMINA_CLI_CONTRACT.md` và `docs/CLI_DISCOVERY_REPORT.md`.
- [x] Xây dựng `prototype/poc_seedance.py` & `tests/test_m1_poc.py` (9/9 unit test mock PASS).
- [x] Chạy thử end-to-end 1 video Seedance thật, poll `submitId`, tải video và xác minh `ffprobe` thành công.
