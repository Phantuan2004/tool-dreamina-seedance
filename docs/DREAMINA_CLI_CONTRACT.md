# DREAMINA CLI CONTRACT

Tài liệu đặc tả giao tiếp thực tế với **Dreamina Canvas CLI** (`dreamina-canvas.exe`), được kiểm chứng trực tiếp từ binary cài đặt trên môi trường Windows, kết quả `schema`, `model ls`, `auth`, và tài liệu kỹ năng đi kèm bản phát hành.

Quy ước nhãn kiểm chứng:
- **VERIFIED**: Đã kiểm chứng trực tiếp qua output thực tế của binary / `schema` / `model ls` / tài liệu đi kèm cùng bản `1.5.2`.
- **UNVERIFIED**: Chưa chạy thực tế (ví dụ: giá trị runtime khi một video Seedance đang chạy/hoàn tất/tải xuống vì chưa thực hiện lệnh tốn credit).
- **UNSUPPORTED**: CLI không hỗ trợ tính năng này.

---

## 1. Thông tin môi trường & Binary

| Hạng mục | Giá trị | Trạng thái |
|---|---|---|
| Executable name | `dreamina-canvas.exe` (không phải `dreamina`) | **VERIFIED** |
| Executable path | `C:\Users\Tuan Izi\bin\dreamina-canvas.exe` | **VERIFIED** |
| CLI version | `1.5.2` (commit `3b9942b7`, buildTime `2026-12-03T11:45:25Z`, edition `public`, distribution `global`) | **VERIFIED** |
| OS / WSL requirement | Native Windows AMD64, **không cần WSL** | **VERIFIED** |
| Bundled skill path | `C:\Users\Tuan Izi\.agents\skills\dreamina-canvas-cli\` | **VERIFIED** |
| FFprobe path (máy local) | `C:\Users\Tuan Izi\ffmpeg-2026-10-12-git-615b07170e-full_build\ffmpeg-2026-10-12-git-615b07170e-full_build\bin\ffprobe.exe` | **VERIFIED** |

---

## 2. Global Flags & Envelope JSON

### Global Flags (**VERIFIED**)
- `--format json` | `--format table`: Chọn định dạng output. Adapter bắt buộc truyền `--format json`.
- `--non-interactive`: Tắt prompt tương tác stdin (bắt buộc cho headless subprocess).
- `--yes`: Tự động đồng ý với prompt xác nhận cục bộ được phép (không vượt qua chính sách an toàn hay hạn mức credit chưa được cấp phép nếu dùng `--credit-ceiling`).
- `--profile <name>`: Profile đăng nhập local (mặc định `"default"`).

### Envelope JSON chuẩn (`schemaVersion: "2"`) (**VERIFIED**)
- Thành công (`exit code 0`):
  ```json
  {
    "schemaVersion": "2",
    "ok": true,
    "data": { ... },
    "meta": {
      "requestId": "...",
      "operationRef": "..." // optional
    }
  }
  ```
- Thất bại (`exit code != 0`) (**ghi ra `stderr`**, `stdout` thường rỗng — đã kiểm chứng thực tế trên exit `2`, `11`, `20`):
  ```json
  {
    "schemaVersion": "2",
    "ok": false,
    "error": {
      "code": 3,
      "message": "Authentication is required.",
      "diagnostics": [{ "detail": "...", "suggestion": "..." }],
      "reason": "...",
      "operationRef": "...",
      "localStorage": { "store": "...", "stage": "...", "reason": "...", "submissionPhase": "..." }
    },
    "creditConfirmation": { "reason": "unconfirmed", "minimumCreditCeiling": 120 },
    "partialData": { "items": [{ "nodeId": "node_xxx", "submitId": "uuid" }] }
  }
  ```
  *Lưu ý:* `creditConfirmation` và `partialData` xuất hiện trong trường hợp cần xác nhận credit (`exit code 10`, `error.code: 40018`) theo tài liệu đi kèm (**VERIFIED** từ `references/credits-and-hitl.md`, cấu trúc runtime thực tế khi chạm ngưỡng: **UNVERIFIED**).

### Declared Exit Codes (**VERIFIED** từ `schema` & `SKILL.md`)
| Exit Code | Ý nghĩa |
|---|---|
| `0` | Thành công (`ok: true`) |
| `1` | Lỗi khác (transport/service/general failure). **Không chứng minh request chưa lên server — không tự replay write.** |
| `2` | Lỗi tham số đầu vào / local validation failed (chưa gửi request lên server) |
| `10` | Cần xác nhận credit (`error.code: 40018`), node đã save, chưa trừ tiền |
| `11` | Yêu cầu đăng nhập (`Authentication is required`) |
| `13` | Bị chặn bởi policy / safety / permission |
| `20` | Operation chưa hoàn tất (timeout/interrupted wait hoặc trạng thái không xác định `40012`) — dùng `operation status/wait` để tiếp tục theo dõi |

---

## 3. Authentication Commands

| Command | Trạng thái | Ghi chú thực tế |
|---|---|---|
| `dreamina-canvas auth status --format json` | **VERIFIED** | Đọc trạng thái credential local (`loggedIn`, `expiresAt`, `credentialStorage: "keyring"`, `profile`, `region`, `environment`, `authMode: "oauth"`). Không tốn network verify. |
| `dreamina-canvas auth account --format json` | **VERIFIED** | Gọi server kiểm tra tài khoản hiện tại (`userId`, `displayName`, `availableCredits`, `isVip`, `vipLevel`, `teamSpaceDiscovery`). Trả exit `11` hoặc `error.code=3` nếu chưa đăng nhập. |
| `dreamina-canvas auth login --non-interactive --format json` | **VERIFIED** | Dùng OAuth Device Flow. Trả `data.status: "authorization_required"` cùng `data.challenge` (`deviceCode`, `userCode`, `verificationUri`, `verificationUriComplete`, `pollSeconds`, `expiresAt`). Hỗ trợ `--no-browser` nếu không muốn CLI tự mở trình duyệt. |
| `dreamina-canvas auth wait --device-code <deviceCode> --timeout 5m --format json` | **VERIFIED** | Chờ xác nhận OAuth trên trình duyệt. Trả `data.status: "logged_in"` khi xong; `error.code: 40011` nếu hết timeout chờ; `error.code: 40014` nếu challenge hết hạn. |
| `dreamina-canvas auth refresh --format json` | **VERIFIED** (cú pháp) / **UNVERIFIED** (runtime) | Có trong `auth --help`. |
| `dreamina-canvas auth logout --format json` | **VERIFIED** (`schema`) / **UNVERIFIED** (runtime) | Xóa trạng thái đăng nhập local của profile hiện tại; exit codes `[0, 1]`, trả `data: { "loggedOut": true }`. |
| Tự động lấy cookie/token trình duyệt | **UNSUPPORTED** | Nghiêm cấm theo quy tắc bảo mật và cơ chế keyring của CLI. |

---

## 4. Canvas (Project) Commands

Dreamina CLI quản lý node sinh video bên trong **Canvas (Project)** định danh bằng `projectId` (UUID):

- `dreamina-canvas canvas ls --format json` (**VERIFIED**):
  Trả `data.items[]` gồm `{ projectId, name, createdAt, updatedAt, webUrl }`, `hasMore`.
- `dreamina-canvas canvas current --format json` (**VERIFIED**):
  Trả `data.currentCanvas` (`null` nếu chưa bind).
- `dreamina-canvas canvas create "<name>" [--use] [--project-id <uuid>] --non-interactive --format json` (**VERIFIED** từ `schema canvas create`):
  Trả `data.project` (`projectId`, `name`, `createdAt`, `updatedAt`, `webUrl`), `draftVersion`, `current`.

---

## 5. Seedance Video Models & Capabilities (**VERIFIED** từ `model ls --type video`)

Các model Seedance thực tế CLI hỗ trợ tại thời điểm khảo sát:

| Canonical Model ID | Display Name | Aliases | Modes hỗ trợ | Aspect Ratios | Resolutions | Duration (giây) | Prompt Max Length |
|---|---|---|---|---|---|---|---|
| `seedance_2.0` | Dreamina Seedance 2.0 | `seedance2.0` | `t2v`, `first_last_frame`, `m2v` | `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` | `480p`, `720p`, `1080p`, `4K` | `4..15` (step 1) | `4000` |
| `seedance_2.0_fast` | Dreamina Seedance 2.0 Fast | `seedance2.0fast` | `t2v`, `first_last_frame`, `m2v` | `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` | `480p`, `720p` | `4..15` (step 1) | `4000` |
| `seedance_2.0_mini` | Dreamina Seedance 2.0 Mini | `seedance2.0mini` | `t2v`, `first_last_frame`, `m2v` | `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` | `480p`, `720p` | `4..15` (step 1) | `4000` |
| `seedance_2.5` | Dreamina Seedance 2.5 | `seedance2.5` | `t2v`, `first_last_frame`, `m2v` | `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` | `480p`, `720p`, `1080p`, `4k` | `4..30` (step 1) | `15000` |
| `seedance_2.5_draft` | Dreamina Seedance 2.5 Draft | `seedance2.5draft` | `t2v`, `first_last_frame`, `m2v` | `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` | `480p` | `4..30` (step 1) | `15000` |
| `seedance_2.5_flash` | Dreamina Seedance 2.5 Flash | `seedance2.5_flash` | `t2v`, `first_last_frame`, `m2v` | `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` | `480p`, `720p` | `4..30` (step 1) | `15000` |
| `seedance_pro_fast` | Dreamina Seedance 1.0 Fast | `seedance1.0fast` | `t2v`, `first_last_frame` | `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` | `720p`, `1080p` | `5..10` (step 1) | `4000` |

### Quy tắc Mode & Tham chiếu (References) (**VERIFIED**)
- `t2v`: Text-to-Video. Không cho phép `--ref` (kể cả text node). `--prompt` bắt buộc (`minLength: 1`).
- `first_last_frame`: 1 ảnh (khung hình đầu) hoặc 2 ảnh theo thứ tự (khung đầu, khung cuối). `--prompt` tùy chọn (`minLength: 0`). Mode `i2v` **UNSUPPORTED** (phải map sang `first_last_frame` hoặc `m2v`).
- `m2v`: Multimodal-to-Video (trừ `seedance_pro_fast` không hỗ trợ `m2v`). Hỗ trợ ảnh/video/audio theo giới hạn từng model (ví dụ `seedance_2.0*`: tối đa 12 ref gồm 0..9 image, 0..3 video, 0..3 audio; `seedance_2.5`: tối đa 50 ref gồm 0..30 image, 0..10 video, 0..10 audio).
- Giá trị truyền vào `--ref`:
  - `res:<resourceId>` (cho file ảnh/video/audio đã upload lên project bằng `resource upload`).
  - `node:<nodeId>` (cho node sẵn có trên cùng canvas).
  - Truyền đường dẫn file local trực tiếp vào `--ref`: **UNSUPPORTED** (bắt buộc upload trước qua `resource upload --project-id <pid> --file <path> --type image`).
- `--count`: Số lượng output trên 1 node (`1..4`, mặc định `1`).

---

## 6. Video Generation, Task ID & Submission Flow

### Bước 6.1 Upload ảnh tham chiếu (nếu có) (**VERIFIED** schema)
```powershell
dreamina-canvas resource upload --project-id "<project_uuid>" --file "<local_path>" --type image --non-interactive --format json
```
- Output `data`: `{ "sourceProjectId": "...", "resourceId": "...", "mediaType": "image" }`.
- Lưu ý: Có thể truyền `--resource-id <uuid>` để giữ idempotency khi retry upload (**VERIFIED** từ `--help`).

### Bước 6.2 Tạo & Submit Video Generation Node
Có 2 phương án từ CLI:

#### Phương án A (Khuyên dùng cho Scheduler/Recovery): Save trước hoặc `--run` với `--submit-id` do app sinh sẵn
1. App sinh trước `submit_id = str(uuid.uuid4())` và lưu vào SQLite TRƯỚC khi gọi subprocess.
2. Gọi một trong hai luồng:
   - **Luồng gộp (`node create video --run`)**:
     ```powershell
     dreamina-canvas node create video `
       --project-id "<project_uuid>" `
       --mode t2v `
       --model "<canonical_model>" `
       --ratio "<ratio>" `
       --resolution "<resolution>" `
       --duration <seconds> `
       --count 1 `
       --prompt "<prompt>" `
       --title "<title>" `
       --submit-id "<client_uuid>" `
       --run [--credit-ceiling <n> | --yes] `
       --non-interactive --format json
     ```
     - Đã kiểm chứng `--dry-run --run` (**VERIFIED**).
     - Output `data` theo schema: `node` (`nodeId`, `projectId`, `status`, `resources`), `quote` (`maxCredits`, `confirmable`, `confirmationRequired`), `approval` (`creditCeiling`), `submission` (`submitId`, `state`, `resources`, `error`).
   - **Luồng tách bước (Quote trước khi Run)**:
     1. `node create video ...` (không `--run`) → lưu draft, lấy `data.node.nodeId`.
     2. `node quote --project-id <pid> --node-id <nid> --format json` → lấy `data.totalMaxCredits`, `data.confirmationRequired`.
     3. (Nếu cần) `node confirm --project-id <pid> --node-id <nid> --credit-ceiling <n> --format json` → lấy `data.creditConfirmationToken`.
     4. `node run --project-id <pid> --node-id <nid> --submit-id <client_uuid> [--credit-token <token>] --non-interactive --format json` → lấy `data.items[0].submitId`.

### Task ID Format (**VERIFIED**)
- `submitId` (chính là `operationRef` trong CLI) có định dạng **UUID** (ví dụ chuẩn UUIDv4).
- `nodeId` có định dạng `node_<alphanumeric>` (đã quan sát thực tế: `node_4kyxayyzva`).
- `projectId` có định dạng **UUID** (đã quan sát thực tế: `4cd81bf6-7d1d-421d-9d6c-76111f07a080`).
- `resourceId` có định dạng lowercase UUID hoặc `resource_<digits>[-<index>]` (**VERIFIED** từ `schema` và `references/identity-and-references.md`).

### Kết quả submission thực tế (**VERIFIED** qua PoC live)
- Đã kiểm chứng với `seedance_2.0_fast`, `t2v`, `480p`, `4s`, `--submit-id <client_uuid>` trên canvas `1d439695-cb1b-4fa1-a8eb-3ef7f8407abb`:
  - `node.nodeId`: `"node_b6ctmfpvyc"`
  - `quote`: `{ "maxCredits": 40, "draftVersion": 1, "confirmable": true, "confirmationRequired": false }`
  - `submission.submitId`: giữ nguyên chính xác UUID do client truyền vào (`96f67123-aa38-4fcd-aeaf-f67b399e14d9`)
  - `submission.state`: `"accepted"`
  - `submission.resources`: `[{ "resourceId": "53429b2b-b830-4290-9f56-3e731eb919ad" }]`
- Các giá trị lỗi khi chạm ngưỡng credit cao (`exit 10`, `error.code: 40018`): **VERIFIED** từ tài liệu schema & `references/credits-and-hitl.md`, chưa kích hoạt thực tế (**UNVERIFIED** runtime).

---

## 7. Task Monitoring & Polling

- Lệnh kiểm tra trạng thái 1 lần (dùng cho non-blocking polling loop trong Scheduler):
  ```powershell
  dreamina-canvas operation status "<submitId>" --project-id "<project_uuid>" --format json
  ```
  (**VERIFIED** schema & help).
- Lệnh chờ blocking (có thể dùng trong PoC hoặc worker riêng):
  ```powershell
  dreamina-canvas operation wait "<submitId>" --project-id "<project_uuid>" --timeout 10m --interval 5s --format json
  ```
  (**VERIFIED** schema & help).
- Output `data` theo `schema operation status` (**VERIFIED** schema & runtime):
  - `operationRef`: string (`submitId`)
  - `state`: string — đã xác minh thực tế chuyển từ `"running"` → `"succeeded"` (ngoài ra tài liệu `recovery-and-idempotency.md` mô tả `pending`, `awaiting_confirmation`, `failed`, v.v.)
  - `submissionOutcome`: string (optional — đã xác minh giá trị `"accepted"`)
  - `submission`: `{ state, resubmittable }` (optional — đã xác minh khi hoàn tất: `{ "state": "completed", "resubmittable": false }`; có thể là `absent` nếu record hết hạn)
  - `resources[]`: mảng `{ sourceProjectId?, resourceId, state, serviceCode?, message?, diagnostics?, width?, height?, format? }` — đã xác minh thực tế `state` chuyển từ `"running"` → `"succeeded"` (tài liệu mô tả thêm `pending`, `failed`)
- **Progress percentage (`0%..100%`)**: **UNSUPPORTED**. CLI không cung cấp trường tiến độ phần trăm.
- **Cancel remote job**: **UNSUPPORTED** (không có subcommand `operation cancel` trong `operation --help`). Chỉ có thể hủy job ở trạng thái `PENDING` local hoặc ngừng polling ở app.
- **Trạng thái lỗi runtime (`failed` / `rejected`)**: Chưa kích hoạt lỗi thật trên server (**UNVERIFIED** runtime, cấu trúc lỗi dựa trên `schema` và `references/recovery-and-idempotency.md`).

---

## 8. Download Mechanism (**VERIFIED** schema & runtime)

```powershell
dreamina-canvas resource download "<resourceId>" --project-id "<project_uuid>" --output "<local_file_path.mp4>" --format json
```
- **Flag bắt buộc dùng:** `--output` (hoặc `-o`), **không dùng** `--out` (**VERIFIED**).
- Output `data` thực tế đã kiểm chứng (**VERIFIED**):
  ```json
  {
    "resourceId": "53429b2b-b830-4290-9f56-3e731eb919ad",
    "path": "C:\\...\\prototype\\output\\scene_001.mp4",
    "size": 4656983,
    "sha256": "35f2bef0d0096bf10fb5912d1209a779ed3ea20e0e30978a76b77d6fc94db6af"
  }
  ```
  *Lưu ý thực tế:* Trường `contentType` là optional và có thể **không có mặt** trong JSON trả về (đã quan sát thực tế bị lược bỏ). Do đó tầng Download/Verify không được phụ thuộc cứng vào `contentType` mà phải kiểm tra file thực tế và `ffprobe`.
- Cơ chế tải lại khi lỗi mạng: Gọi lại `resource download <resourceId> --project-id <project_uuid> --output <path> --format json` hoàn toàn không tạo lại video và không tốn thêm credit (**VERIFIED** thiết kế CLI).
- Kiểm tra file thực tế sau tải: Đã xác minh bằng `ffprobe` trả về stream video `h264` (`864x496`), stream audio `aac`, container `mov,mp4,m4a,3gp,3g2,mj2`, thời lượng `4.096s`, kích thước `4,656,983` bytes (**VERIFIED**).

---

## 9. Read-only Inspection Commands (phục vụ Recovery & Diagnostics)

- `dreamina-canvas node ls --project-id "<pid>" --format json` (**VERIFIED** thực tế): trả danh sách `nodeId`, `type`, `status`, `title`, `tags`, `draftVersion`.
- `dreamina-canvas node show --project-id "<pid>" --node-id "<nid>" --format json` (**VERIFIED** thực tế): trả chi tiết `node` (`status`, `resources[]`, `generation`, `layout`).
- `dreamina-canvas resource get "<resourceId>" --project-id "<pid>" --format json` (**VERIFIED** schema): trả `status`, `video` metadata (`width`, `height`, `durationSeconds`, `fps`, `resolution`), `errorCode`, `sizeBytes`, `format`.

---

## 10. Giới hạn đã xác định & Khoảng trống cần lưu ý cho thiết kế

1. **Mọi tác vụ video đều gắn với Canvas (`projectId`)**: Không thể gửi prompt "trống" không có project; mỗi Project trong Dreamina Controller nên ánh xạ 1-1 với một Dreamina Canvas (`projectId` lưu trong bảng `projects`).
2. **Không có `i2v` mode**: Giao diện người dùng khi chọn ảnh tham chiếu phải map thành `first_last_frame` (1 ảnh đầu hoặc 2 ảnh đầu-cuối) hoặc `m2v` (đa phương tiện, tùy model hỗ trợ).
3. **Không có progress % và không có `operation cancel`**: UI Monitor không được vẽ thanh % giả; trạng thái hiển thị theo state machine + thời gian đã trôi qua.
4. **Cơ chế Credit Gate (exit code `10`)**: Trong batch 50 job, nếu không truyền `--credit-ceiling` đủ hoặc `--yes` theo ngưỡng đã duyệt, CLI sẽ dừng ở exit `10` tại bước quote. Controller cần cấu hình rõ chính sách duyệt credit (ví dụ: hiển thị quote tổng hoặc per-job ceiling do người dùng duyệt trước khi chạy batch).
5. **Local CLI State Storage**: CLI tự duy trì operation journal local (có thể cấu hình qua `DREAMINA_CANVAS_STATE_DIR`) và trả `localStorageWarning` hoặc `error.localStorage`. Luôn truyền `--project-id` rõ ràng để không phụ thuộc `currentCanvas` toàn cục của CLI.
