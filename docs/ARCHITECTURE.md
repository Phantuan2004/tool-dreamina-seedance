# Dreamina Controller — Tài liệu Kiến trúc Phần mềm

Tài liệu này mô tả cấu trúc phân lớp, lược đồ cơ sở dữ liệu, máy trạng thái (State Machine), cơ chế khôi phục sau sự cố (Crash Recovery) và quy trình tải/xác minh file của **Dreamina Controller**.

---

## 1. Kiến trúc phân lớp (Layered Architecture)

```text
+-------------------------------------------------------------------+
| Presentation Layer (dreamina_controller/ui/)                      |
|   MainWindow, DashboardWidget, ProjectEditorWidget,               |
|   GenerationMonitorWidget, SettingsWidget, UiEventBridge          |
+-------------------------------------------------------------------+
| Application Layer (dreamina_controller/services/)                 |
|   ProjectService, GenerationService, DownloadService,             |
|   RecoveryService                                                 |
+-------------------------------------------------------------------+
| Scheduler Layer (dreamina_controller/scheduler/)                  |
|   JobScheduler, JobWorker, JobStateMachine                        |
+-------------------------------------------------------------------+
| Infrastructure Layer (dreamina_controller/adapters/dreamina/,     |
|                       dreamina_controller/utils/)                 |
|   DreaminaAdapter, ProcessRunner, OutputParser, Detector,         |
|   CapabilityValidator, MediaProbe (FFprobe), FileManager          |
+-------------------------------------------------------------------+
| Persistence Layer (dreamina_controller/repositories/, core/)      |
|   Database (SQLite WAL + Migrations), ProjectRepository,          |
|   JobRepository, AssetRepository, SettingsRepository              |
+-------------------------------------------------------------------+
```

### Nguyên tắc ranh giới giữa các tầng
- **Presentation (`ui/`)**: Không bao giờ gọi `subprocess` trực tiếp và không chạy tác vụ CLI/FFprobe nặng trên Qt UI thread. Các lệnh kiểm tra kết nối, nạp model, đối soát thủ công hoặc tải lại chạy trên `QThread` qua `run_in_background`.
- **Giao tiếp bất đồng bộ**: Các thread nền (`JobScheduler`, `JobWorker`, `DownloadService`) chỉ phát sự kiện thông qua `EventBus`; `UiEventBridge` nhận sự kiện và phát `pyqtSignal` về main thread của Qt để cập nhật bảng và số liệu.
- **Infrastructure (`adapters/dreamina/`)**: Mọi lệnh gọi `dreamina-canvas.exe` đều đi qua `DreaminaAdapter` → `ProcessRunner` với cờ `--format json --non-interactive` và xử lý UTF-8 đầy đủ trên Windows.

---

## 2. Cấu trúc mã nguồn

```text
dreamina_controller/
├── app.py                      # Composition root & khởi chạy QApplication
├── core/
│   ├── config.py               # AppConfig & đường dẫn mặc định (%LOCALAPPDATA%)
│   ├── database.py             # SQLite WAL, transaction() và migrations
│   ├── events.py               # EventBus thread-safe
│   └── logger.py               # RotatingFileHandler & shutdown_logging()
├── adapters/
│   └── dreamina/
│       ├── detector.py         # Tự động phát hiện dreamina-canvas.exe & version
│       ├── process_runner.py   # Subprocess wrapper (CREATE_NO_WINDOW trên Windows)
│       ├── output_parser.py    # Parse JSON envelope schemaVersion "2" & map lỗi
│       ├── capability.py       # Parse model ls --type video & validate thông số
│       ├── errors.py           # Phân cấp exception theo exit code (0,1,2,10,11,13,20)
│       └── adapter.py          # Facade cấp cao cho Services & Scheduler
├── models/
│   ├── project.py              # Project & ProjectStats
│   ├── generation_job.py       # GenerationJob, GenerationSettings, JobStatus
│   └── asset.py                # Asset (metadata video đã tải & verify)
├── repositories/
│   ├── project_repository.py   # CRUD projects, bind Dreamina Canvas, thống kê
│   ├── job_repository.py       # CRUD & batch transaction cho generation_jobs
│   ├── asset_repository.py     # Upsert & đếm assets đã xác minh
│   └── settings_repository.py  # Lưu/đọc cấu hình trong app_settings
├── scheduler/
│   ├── state_machine.py        # ALLOWED_TRANSITIONS & kiểm soát chuyển trạng thái
│   ├── job_worker.py           # Tạo Canvas, upload ref, submit idempotent & poll
│   └── job_scheduler.py        # Vòng lặp nền, concurrency limit, pause/resume
├── services/
│   ├── project_service.py      # Nghiệp vụ project & parser import TXT/CSV/JSON
│   ├── generation_service.py   # Điều phối batch, retry an toàn, cancel, reset UNKNOWN
│   ├── download_service.py     # Tải video, kiểm tra size/SHA-256/FFprobe, lưu Asset
│   └── recovery_service.py     # Khôi phục & đối soát read-only khi mở lại app
├── ui/
│   ├── theme.py                # Dark theme QSS (#121212, #1C1C1E, #23272F)
│   ├── async_worker.py         # QThread helper & UiEventBridge
│   ├── dashboard.py            # Màn hình 1: Dashboard (CLI, Account Tier, Sign In/Out)
│   ├── auth_dialog.py          # Hộp thoại OAuth Device Flow & Sign Out
│   ├── project_editor.py       # Video Studio & Image Studio độc lập theo media_type
│   ├── generation_monitor.py   # Màn hình 4: Generation Monitor (Video & Image)
│   ├── settings.py             # Màn hình 5: Settings
│   └── main_window.py          # Cửa sổ chính, điều hướng & lifecycle shutdown
└── utils/
    ├── file_manager.py         # Đặt tên scene_XXX.mp4, temp staging & chống ghi đè
    └── media_probe.py          # Kiểm tra video bằng ffprobe.exe (kèm fallback MP4 ftyp)
```

---

## 3. Lược đồ Cơ sở dữ liệu (SQLite)

Database mặc định đặt tại `%LOCALAPPDATA%\DreaminaController\dreamina_controller.db` (nằm ngoài OneDrive) với `PRAGMA journal_mode = WAL;` và `PRAGMA foreign_keys = ON;`.

- **`projects`**: `id`, `name`, `output_dir`, `dreamina_project_id` (Canvas UUID trên Dreamina), `dreamina_web_url`, `media_type` (`video` hoặc `image`, bổ sung ở migration v2), `created_at`, `updated_at`.
- **`generation_jobs`**: `id`, `project_id`, `scene_number` (duy nhất trong mỗi project), `prompt`, `model`, `settings_json`, `task_id` (UUID sinh từ client truyền vào `--submit-id`), `dreamina_node_id`, `resource_id`, `status`, `retry_count`, `error_message`, `submitted_at`, `completed_at`, `created_at`, `updated_at`.
- **`assets`**: `id`, `job_id` (duy nhất), `file_path`, `file_size`, `duration`, `sha256`, `width`, `height`, `format_name`, `verified`, `created_at`.
- **`app_settings`**: `key`, `value`, `updated_at`.
- **`schema_migrations`**: Lưu lịch sử các phiên bản migration đã chạy.

---

## 4. Máy trạng thái & Cơ chế chống gửi trùng (Idempotency / Recovery)

```text
PENDING -> SUBMITTING -> PROCESSING -> COMPLETED -> DOWNLOADING -> VERIFIED
   ^          |              |             |             |
   |          v              v             v             v
   +------- UNKNOWN <--------+           FAILED <--------+
              |                            |
              +-> (đối soát read-only) ----+-> COMPLETED (nếu đã có resource_id)
                                           +-> PENDING (retry tạo mới nếu chưa có resource_id)
```

### Quy trình đảm bảo không tạo trùng video & không mất dữ liệu
1. **Ghi nhận trước khi gọi CLI:** Trước khi chạy `dreamina-canvas node create video --run`, `JobWorker` tự sinh một `submit_id` (UUIDv4), lưu `status = SUBMITTING` và `task_id = submit_id` vào SQLite trong transaction, sau đó mới truyền `--submit-id <submit_id>` xuống CLI.
2. **Xử lý lỗi không chắc chắn:** Nếu lệnh submit bị timeout, lỗi mạng hoặc app bị tắt ngang khi đang ở `SUBMITTING`:
   - Khi khởi động lại, `RecoveryService` chuyển mọi job `SUBMITTING` sang `UNKNOWN`.
   - `RecoveryService` gọi lệnh chỉ đọc `dreamina-canvas operation status <task_id> --project-id <dreamina_project_id>`.
   - Nếu server báo `pending`/`running` → chuyển về `PROCESSING` để tiếp tục poll.
   - Nếu server báo `succeeded` → chuyển sang `COMPLETED` để tải video về mà không tạo lại.
   - Nếu server báo `submission.state == "absent"` hoặc mất kết nối khi đối soát → giữ nguyên `UNKNOWN` và thông báo người dùng kiểm tra thủ công trên Canvas Web trước khi reset.
3. **Retry khi lỗi tải file:** Nếu job đã có `resource_id` mà tải về hoặc verify thất bại, `task_id` và `resource_id` vẫn được giữ lại. Khi bấm `Retry`, app chỉ đưa job về `COMPLETED` để tải lại, tuyệt đối không gọi lại lệnh sinh video.

---

## 5. Quản lý tải file & Đặt tên theo Scene

1. File video được tải trước vào đường dẫn tạm `.tmp_scene_<NNN>_job<ID>.part.mp4` trong thư mục output của project.
2. `DownloadService` lần lượt kiểm tra:
   - File tồn tại và kích thước > 0 byte (khớp với `size` CLI trả về nếu > 0).
   - Khớp mã băm `SHA-256` do CLI trả về (nếu có).
   - `MediaProbe` (`ffprobe.exe`) xác nhận có stream `video`, `duration > 0`, `width/height > 0` (hoặc kiểm tra header `ftyp` MP4 nếu máy chưa cài `ffprobe`).
3. Chỉ khi đạt tất cả kiểm tra trên, file mới được chuyển nguyên tử (`os.replace`) sang tên chuẩn `scene_<NNN>.mp4` dựa theo `scene_number` (không phụ thuộc thứ tự hoàn thành) và đánh dấu `VERIFIED`.
4. **Chống ghi đè file lạ:** Nếu tại `scene_<NNN>.mp4` đã có file sẵn mà không thuộc quyền sở hữu của `job_id` hiện tại trong bảng `assets`, hệ thống giữ nguyên file cũ và lưu file mới thành `scene_<NNN>_job<ID>.mp4`.
