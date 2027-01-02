"""Lightweight internationalization (English / Vietnamese) for Dreamina Controller."""

from __future__ import annotations

from typing import Any

SUPPORTED_LANGUAGES: tuple[tuple[str, str], ...] = (
    ("en", "English"),
    ("vi", "Tiếng Việt"),
)

_CURRENT_LANGUAGE = "en"


def normalize_language(lang: str | None) -> str:
    """Normalize language code to 'en' or 'vi'."""
    if not lang:
        return "en"
    cleaned = str(lang).strip().lower()
    if cleaned.startswith("vi"):
        return "vi"
    return "en"


def get_language() -> str:
    """Return active UI language code ('en' or 'vi')."""
    return _CURRENT_LANGUAGE


def set_language(lang: str | None) -> str:
    """Set active UI language code globally and return normalized value."""
    global _CURRENT_LANGUAGE
    _CURRENT_LANGUAGE = normalize_language(lang)
    return _CURRENT_LANGUAGE


TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        # App / Main Window
        "app.window_title": "Dreamina Controller — Seedance Video Batch Manager",
        "app.brand": "Dreamina Controller",
        "app.sub_brand": "AI Image & Video Studio",
        "app.ready": "Ready",
        "nav.dashboard": "Dashboard",
        "nav.video_studio": "Video Studio",
        "nav.image_studio": "Image Studio",
        "nav.monitor": "Generation Monitor",
        "nav.settings": "Settings",
        "status.running_recovery": "Running startup job recovery...",
        "status.recovery_none": "Startup recovery complete: no interrupted jobs.",
        "status.recovery_summary": "Startup recovery: {summary}",
        "status.recovery_interrupted": "interrupted submitting: {count}",
        "status.recovery_resumed": "resumed processing: {count}",
        "status.recovery_completed": "completed: {count}",
        "status.recovery_downloads": "resumed downloads: {count}",
        "status.recovery_unknown": "UNKNOWN requiring attention: {count}",
        "status.recovery_failed": "Startup recovery failed: {err}",
        "status.batch_started": "Batch generation queue started.",
        "status.batch_stopped": "Batch generation queue stopped.",
        "status.batch_stopped_failed": "Queue stopped due to scene failure: {err}",
        "status.settings_saved": "Settings saved and applied.",
        "status.auth_updated": "Authentication status updated.",
        "status.scene_transition": "Scene {scene:03d} -> {status}",
        "status.job_transition": "Job -> {status}",
        "status.asset_verified": "Verified Scene {scene:03d}: {path}",
        "status.auth_required": "Auth required: {msg}",
        "dialog.manual_reconcile.title": "Manual Reconciliation Needed",
        "dialog.manual_reconcile.body": (
            "{count} job(s) remain in UNKNOWN state after startup recovery.\n"
            "Please inspect them in Generation Monitor before resetting."
        ),
        # Common buttons
        "common.sign_in": "Sign In",
        "common.sign_out": "Sign Out",
        "common.refresh": "Refresh",
        "common.browse": "Browse...",
        "common.cancel": "Cancel",
        "common.ok": "OK",
        "common.clear": "Clear",
        "common.error": "Error",
        "common.checking": "Checking...",
        "common.not_found": "Not Found",
        # Dashboard
        "dashboard.title": "Dashboard",
        "dashboard.refresh_status": "Refresh Status",
        "dashboard.checking_cli": "Checking Dreamina CLI...",
        "dashboard.cli_connection_lbl": "<b>Dreamina CLI Connection:</b>",
        "dashboard.auth_status_lbl": "<b>Authentication Status:</b>",
        "dashboard.exec_version_lbl": "<b>Executable / Version:</b>",
        "dashboard.account_credits_lbl": "<b>Account / Credits:</b>",
        "dashboard.metric.projects": "Total Projects",
        "dashboard.metric.total_scenes": "Total Scenes",
        "dashboard.metric.completed": "Completed",
        "dashboard.metric.processing": "Processing",
        "dashboard.metric.pending": "Pending",
        "dashboard.metric.failed": "Failed / Unknown",
        "dashboard.metric.downloaded": "Downloaded (Verified)",
        "dashboard.projects_title": "Projects",
        "dashboard.projects_hint": "Double-click a project to open it in Video / Image Studio.",
        "dashboard.kind.image": "Image",
        "dashboard.kind.video": "Video",
        "dashboard.project_item": (
            "[{kind}] {name}   —   {total} scenes "
            "(Verified: {verified}, Processing: {processing}, Failed: {failed})   |   {output_dir}"
        ),
        "dashboard.seedance_ready": "Seedance ready",
        "dashboard.seedance_unverified": "Seedance unverified",
        "dashboard.connected": "Connected ({seedance})",
        "dashboard.cli_not_found": "CLI Not Found",
        "dashboard.cli_not_configured": "Not installed / path not configured",
        "dashboard.authenticated": "Authenticated",
        "dashboard.account_detail": "{user} | Credits: {credits} | Tier: {tier}",
        "dashboard.signed_in": "Signed in",
        "dashboard.not_signed_in": "Not Signed In",
        "dashboard.click_sign_in": "Click 'Sign In' to authorize Dreamina CLI",
        # Studios (Video & Image)
        "studio.video.title": "Video Studio",
        "studio.image.title": "Image Studio",
        "studio.tier.checking": "Account Tier: Checking...",
        "studio.tier.not_signed_in": "Account: Not Signed In",
        "studio.tier.plan": "Plan: {tier}",
        "studio.new_project": "New Project",
        "studio.rename": "Rename",
        "studio.delete": "Delete",
        "studio.open_canvas_web": "Open Canvas Web",
        "studio.output_folder": "Output Folder:",
        "studio.choose_folder": "Choose Folder...",
        "studio.refresh_models": "Refresh CLI Models",
        "studio.import_prompts": "Import Prompts (TXT/CSV/JSON)",
        "studio.add_scene": "Add Scene",
        "studio.remove_scene": "Remove Scene",
        "studio.table.scene": "Scene",
        "studio.table.prompt": "Prompt",
        "studio.table.model": "Model",
        "studio.table.settings": "Settings",
        "studio.table.status": "Status",
        "studio.table.task_id": "Task ID",
        "studio.table.output_file": "Output File",
        "studio.editor_title": "Scene Editor",
        "studio.editor_scene_title": "Scene {scene:03d} ({status})",
        "studio.prompt_label": "Prompt:",
        "studio.prompt_hint.image": "Enter image prompt for the selected scene...",
        "studio.prompt_hint.video": "Enter video prompt for the selected scene...",
        "studio.cfg.image": "Image Generation Settings (from CLI)",
        "studio.cfg.video": "Video Generation Settings (from CLI)",
        "studio.model_label": "Model:",
        "studio.mode_label": "Mode:",
        "studio.ratio_label": "Aspect Ratio:",
        "studio.resolution_label": "Resolution:",
        "studio.quality_label": "Quality:",
        "studio.background_label": "Background:",
        "studio.duration_label": "Duration:",
        "studio.duration_suffix": " s",
        "studio.count_label": "Count:",
        "studio.credit_ceiling_label": "Credit Ceiling:",
        "studio.credit_auto": "Auto (--yes)",
        "studio.cap.loading_default": "Capabilities: loading from CLI...",
        "studio.cap.loading": "Loading {media} model specs from Dreamina CLI...",
        "studio.cap.loaded": "Loaded {count} {media} model(s) from CLI.",
        "studio.cap.none": "No {media} models returned by CLI.",
        "studio.cap.unavailable": "CLI capabilities unavailable: {err}",
        "studio.media.image": "image",
        "studio.media.video": "video",
        "studio.refs_group": "Reference Images (Shared + Per-Scene)",
        "studio.shared_refs_hdr": "Shared References (Character / Background — all scenes):",
        "studio.add_shared": "Add Shared...",
        "studio.clear_shared": "Clear Shared",
        "studio.scene_refs_hdr": "Per-Scene Image(s) (this scene / matched by Scene #):",
        "studio.add_scene_img": "Add Scene Img...",
        "studio.clear_scene": "Clear Scene",
        "studio.auto_match": "Auto-Match Scene Images by Scene #...",
        "studio.scene_ref_first": "Order: Put Scene image before Shared references",
        "studio.scene_ref_first_tip": (
            "Unchecked: [Shared Refs] then [Scene Image]. Checked: [Scene Image] then [Shared Refs]."
        ),
        "studio.refs_unsupported": "Mode '{mode}' does not support reference images. Switch to {alt}.",
        "studio.refs_supported": "Mode '{mode}' accepts up to {max_refs} total image(s) (Shared + Scene).",
        "studio.refs_supported_min": (
            "Mode '{mode}' supports {min_refs}..{max_refs} image(s) (Shared + Scene). "
            "Add >= {min_refs} image(s) or switch to text-only if not using references."
        ),
        "studio.save_scene": "Save Scene",
        "studio.regenerate_scene": "Regenerate Failed",
        "studio.apply_pending": "Apply to All Pending",
        "studio.apply_all_pending_chk": "Auto-apply config to all PENDING scenes",
        "studio.apply_all_pending_tip": (
            "Configure once for all PENDING scenes in this project. "
            "Video Studio and Image Studio settings are saved independently."
        ),
        "studio.auto_duration_chk": "Per-scene smart Duration by Shot count (1→5s, +2s/shot)",
        "studio.auto_duration_tip": (
            "Each scene keeps its own duration automatically inferred from Shot 1..5 "
            "(5s, 7s, 9s, 11s, 13s). Other settings still apply to all PENDING scenes."
        ),
        "studio.start_batch": "Start Batch Generation",
        "studio.ref_tag.shared": "Shared",
        "studio.ref_tag.scene": "Scene",
        "studio.dlg.new_image_project": "New Image Project",
        "studio.dlg.new_video_project": "New Video Project",
        "studio.dlg.project_name": "Project name:",
        "studio.dlg.select_output": "Select Output Folder",
        "studio.dlg.rename_project": "Rename Project",
        "studio.dlg.new_project_name": "New project name:",
        "studio.dlg.delete_project": "Delete Project",
        "studio.dlg.delete_project_confirm": "Delete project '{name}' and its local job records?",
        "studio.dlg.import_title": "Import Prompts",
        "studio.dlg.import_filter": "Prompt Files (*.txt *.md *.markdown *.csv *.json);;Markdown Files (*.md *.markdown);;All Files (*.*)",
        "studio.dlg.import_empty": "No valid prompts found in file.",
        "studio.dlg.import_done": "Imported {count} scene(s).",
        "studio.dlg.import_done_filtered": (
            "Imported {count} scene(s).\n"
            "Auto-filtered {filtered} video-structured prompt(s) to Image structure."
        ),
        "studio.dlg.import_failed": "Import Failed",
        "studio.dlg.add_scene_prompt": "Prompt:",
        "studio.dlg.paste_scenes_hint": (
            "Paste 1 prompt or multiple scenes (e.g. Scene 1: ... / Scene 2: ...).\n"
            "Multiple scenes will be automatically split into separate rows:"
        ),
        "studio.dlg.added_scenes_count": "Added {count} scene(s).",
        "studio.dlg.cannot_delete_title": "Cannot Delete",
        "studio.dlg.cannot_delete_running": "Cannot delete a scene while it is running.",
        "studio.dlg.select_shared_imgs": "Select Shared Reference Image(s) (Character / Background)",
        "studio.dlg.select_scene_imgs": "Select Scene Reference Image(s)",
        "studio.dlg.image_filter": "Images (*.png *.jpg *.jpeg *.webp *.bmp);;All Files (*.*)",
        "studio.dlg.validation": "Validation",
        "studio.dlg.prompt_empty": "Prompt cannot be empty.",
        "studio.dlg.too_many_refs_title": "Too Many References",
        "studio.dlg.too_many_refs_body": (
            "Mode '{mode}' on '{model}' allows at most {max_refs} reference image(s), "
            "but this scene has {total}."
        ),
        "studio.dlg.save_failed": "Save Failed",
        "studio.dlg.applied_title": "Applied Settings",
        "studio.dlg.applied_body": (
            "Updated {count} PENDING scene(s) with {model} ({summary}) "
            "and {shared_count} shared reference(s).\n"
            "Each scene's own per-scene image(s) were preserved."
        ),
        "studio.dlg.applied_body_per_scene_dur": (
            "Updated {count} PENDING scene(s) with {model} ({summary}) "
            "and {shared_count} shared reference(s).\n"
            "Each scene's own per-scene image(s) and shot-based duration were preserved."
        ),
        "studio.dlg.applied_over_limit": (
            "\n\nWarning: {count} scene(s) exceed mode '{mode}' max {max_refs} ref(s)."
        ),
        "studio.dlg.nothing_gen_title": "Nothing to Generate",
        "studio.dlg.nothing_gen_body": "No PENDING scenes in this project.",
        # Auto-match dialog
        "automatch.title": "Auto-Match Reference Images by Scene #",
        "automatch.intro": (
            "Match generated scene images (e.g. scene_001.png -> Scene 001) to PENDING scenes, "
            "while keeping your Shared References (characters/backgrounds) attached to every scene."
        ),
        "automatch.source_group": "Image Source",
        "automatch.from_project": "From Image Studio Project (Recommended)",
        "automatch.no_image_projects": "No Image Studio projects found",
        "automatch.from_folder": "From Image Folder on Disk",
        "automatch.folder_placeholder": "Select folder containing scene_001.png, scene_002.png...",
        "automatch.options_group": "Matching & Order Options",
        "automatch.rule_label": "Matching Rule:",
        "automatch.rule_scene_number": "Match by Scene Number (scene_001 -> Scene 001)",
        "automatch.rule_sequential": "Sequential Order (1st image -> 1st scene, ...)",
        "automatch.sync_shared": "Sync current Shared References ({count} file(s)) to matched scenes",
        "automatch.include_failed": "Also update FAILED / CANCELLED scenes",
        "automatch.switch_m2v": "Switch PENDING scenes from 't2v' to 'm2v' (supports multi-image components)",
        "automatch.select_folder_title": "Select Scene Images Folder",
        "automatch.missing_source": "Missing Source",
        "automatch.missing_project_msg": "Please select an Image Studio project.",
        "automatch.missing_folder_title": "Missing Folder",
        "automatch.missing_folder_msg": "Please select an image folder.",
        "automatch.failed_title": "Auto-Match Failed",
        "automatch.complete_title": "Auto-Match Complete",
        "automatch.matched_count": "Matched and updated {count} scene(s).",
        "automatch.synced_shared": "Synced {count} shared reference(s) to each matched scene.",
        "automatch.unmatched": "No matching image found for scene(s): {list}",
        "automatch.warnings_hdr": "Warnings:",
        "automatch.more_warnings": "...and {count} more warning(s).",
        # Generation Monitor
        "monitor.title": "Generation Monitor",
        "monitor.tab.image": "Image Generation",
        "monitor.tab.video": "Video Generation",
        "monitor.all_images": "All Image Projects",
        "monitor.all_videos": "All Video Projects",
        "monitor.queue_lbl": "Queue: {state}",
        "monitor.queue.idle": "Idle",
        "monitor.queue.stopped_failed": "Stopped (Failed — inspect error)",
        "monitor.queue.stopped": "Stopped",
        "monitor.queue.paused": "Paused",
        "monitor.queue.running": "Running (concurrency={concurrency})",
        "monitor.project_lbl": "Project:",
        "monitor.status_lbl": "Status:",
        "monitor.all_projects": "All Projects",
        "monitor.all_statuses": "All",
        "monitor.start_queue": "Start Queue",
        "monitor.pause": "Pause",
        "monitor.resume": "Resume",
        "monitor.stop_queue": "Stop Queue",
        "monitor.open_folder": "Open Output Folder",
        "monitor.table.scene": "Scene",
        "monitor.table.prompt": "Prompt",
        "monitor.table.task_id": "Task ID",
        "monitor.table.status": "Status",
        "monitor.table.submitted": "Submitted",
        "monitor.table.elapsed": "Elapsed",
        "monitor.table.action": "Action",
        "monitor.retry": "Retry Selected",
        "monitor.regenerate": "Regenerate (Manual)",
        "monitor.retry_all_failed": "Retry All Failed",
        "monitor.preview.title": "Result Preview",
        "monitor.preview.empty": "Select a scene to view its downloaded image or video.",
        "monitor.preview.not_ready": "No downloaded file yet (status: {status}).",
        "monitor.preview.missing_file": "File not found on disk:\n{path}",
        "monitor.preview.open_file": "Open File",
        "monitor.preview.copy_link": "Copy Path",
        "monitor.preview.copied": "Copied",
        "monitor.preview.play": "Play",
        "monitor.preview.pause": "Pause",
        "monitor.redownload": "Re-download Selected",
        "monitor.reconcile": "Reconcile UNKNOWN",
        "monitor.reset_unknown": "Manual Reset UNKNOWN -> PENDING",
        "monitor.cancel_job": "Cancel Job",
        "monitor.view_error": "View Error Detail",
        "monitor.hint.retry_dl": "Retry download",
        "monitor.hint.retry_err": "Retry / Inspect error",
        "monitor.hint.reconcile": "Reconcile required",
        "monitor.hint.verified": "Verified",
        "monitor.hint.polling": "Polling CLI",
        "monitor.dlg.retry_failed": "Retry Failed",
        "monitor.dlg.no_failed_jobs": "No FAILED or UNKNOWN jobs found to retry.",
        "monitor.dlg.redownload_title": "Re-download",
        "monitor.dlg.no_resource_id": "This job does not have a generated resourceId yet.",
        "monitor.dlg.download_failed": "Download Failed",
        "monitor.dlg.reconcile_title": "Reconcile",
        "monitor.dlg.select_unknown_reconcile": "Select an UNKNOWN job to reconcile.",
        "monitor.dlg.reconcile_failed": "Reconcile Failed",
        "monitor.dlg.reset_title": "Reset UNKNOWN",
        "monitor.dlg.select_unknown_first": "Select an UNKNOWN job first.",
        "monitor.dlg.confirm_reset_title": "Confirm Manual Reset",
        "monitor.dlg.confirm_reset_body": (
            "Have you verified on Dreamina Canvas that Scene {scene:03d} (task_id={task_id}) "
            "did not run or needs a fresh submission?\nResetting clears task_id and sets status to PENDING."
        ),
        "monitor.dlg.cancel_failed": "Cancel Failed",
        "monitor.dlg.details_title": "Scene {scene:03d} Details",
        "monitor.dlg.details_body": (
            "Status: {status}\nTask ID: {task_id}\n"
            "Node ID: {node_id}\nResource ID: {resource_id}\n\n"
            "Detail:\n{msg}"
        ),
        "monitor.dlg.no_error": "No error recorded for this scene.",
        # Settings
        "settings.title": "Settings",
        "settings.cli_path_placeholder": "Auto-detect dreamina-canvas.exe",
        "settings.auto_detect": "Auto-Detect",
        "settings.cli_path_row": "Dreamina CLI Path:",
        "settings.test_connection": "Test Connection",
        "settings.status_row": "CLI & Auth Status:",
        "settings.language_row": "Language / Ngôn ngữ:",
        "settings.concurrency_row": "Concurrency Limit:",
        "settings.polling_row": "Polling Interval:",
        "settings.timeout_row": "CLI Timeout:",
        "settings.seconds_suffix": " s",
        "settings.output_dir_row": "Default Download Directory:",
        "settings.open_logs": "Open Logs Folder",
        "settings.logging_row": "Logging:",
        "settings.save_btn": "Save Settings",
        "settings.saved_title": "Settings Saved",
        "settings.saved_body": "Configuration saved and applied.",
        "settings.browse_cli_title": "Select dreamina-canvas.exe",
        "settings.browse_cli_filter": "Executables (*.exe);;All Files (*.*)",
        "settings.auto_detect_failed": "Auto-Detect Failed",
        "settings.browse_output_title": "Select Default Download Directory",
        # Auth Dialog
        "auth.title": "Sign In to Dreamina CLI",
        "auth.header": "Dreamina Official Authorization",
        "auth.starting": "Starting official Dreamina sign-in flow...",
        "auth.open_page": "Open Authorization Page",
        "auth.copy_link": "Copy Link",
        "auth.signed_in": "Signed in to Dreamina CLI.",
        "auth.unexpected": "Unexpected auth login response: {status}",
        "auth.failed": "Sign-in failed: {err}",
        "auth.challenge_hint": (
            "Your browser should open the Dreamina authorization page automatically.\n"
            "Verify the code below matches the page and confirm sign-in (waiting up to 5 minutes):"
        ),
        "auth.user_code": "User Code: {code}",
        "auth.complete": "Authorization complete!",
        "auth.cancelling": "Cancelling...",
        "auth.timeout": "Sign-in timed out after 5 minutes. Please try again.",
        "auth.expired": "Authorization link expired. Please click Sign In again.",
        "auth.logout_title": "Sign Out of Dreamina CLI",
        "auth.logout_confirm": (
            "Sign out of the current Dreamina CLI profile?\n"
            "You will need to sign in again before submitting or polling jobs."
        ),
        "auth.logout_failed": "Sign Out Failed",
    },
    "vi": {
        # App / Main Window
        "app.window_title": "Dreamina Controller — Trình quản lý tạo Video & Ảnh hàng loạt",
        "app.brand": "Dreamina Controller",
        "app.sub_brand": "Studio Ảnh & Video AI",
        "app.ready": "Sẵn sàng",
        "nav.dashboard": "Tổng quan",
        "nav.video_studio": "Tạo Video",
        "nav.image_studio": "Tạo Ảnh",
        "nav.monitor": "Theo dõi tác vụ",
        "nav.settings": "Cài đặt",
        "status.running_recovery": "Đang khôi phục tác vụ khi khởi động...",
        "status.recovery_none": "Khôi phục xong: không có tác vụ bị gián đoạn.",
        "status.recovery_summary": "Khôi phục khi mở app: {summary}",
        "status.recovery_interrupted": "gián đoạn khi gửi: {count}",
        "status.recovery_resumed": "đang xử lý tiếp: {count}",
        "status.recovery_completed": "đã hoàn tất: {count}",
        "status.recovery_downloads": "tải tiếp: {count}",
        "status.recovery_unknown": "UNKNOWN cần kiểm tra: {count}",
        "status.recovery_failed": "Khôi phục thất bại: {err}",
        "status.batch_started": "Đã bắt đầu hàng đợi tạo hàng loạt.",
        "status.batch_stopped": "Đã dừng hẳn hàng đợi.",
        "status.batch_stopped_failed": "Đã dừng hẳn hàng đợi do có cảnh bị lỗi: {err}",
        "status.settings_saved": "Đã lưu và áp dụng cài đặt.",
        "status.auth_updated": "Đã cập nhật trạng thái đăng nhập.",
        "status.scene_transition": "Cảnh {scene:03d} -> {status}",
        "status.job_transition": "Tác vụ -> {status}",
        "status.asset_verified": "Đã xác minh Cảnh {scene:03d}: {path}",
        "status.auth_required": "Yêu cầu đăng nhập: {msg}",
        "dialog.manual_reconcile.title": "Cần đối soát thủ công",
        "dialog.manual_reconcile.body": (
            "Có {count} tác vụ đang ở trạng thái UNKNOWN sau khi khôi phục.\n"
            "Vui lòng kiểm tra trong mục Theo dõi tác vụ trước khi đặt lại."
        ),
        # Common buttons
        "common.sign_in": "Đăng nhập",
        "common.sign_out": "Đăng xuất",
        "common.refresh": "Làm mới",
        "common.browse": "Chọn...",
        "common.cancel": "Hủy",
        "common.ok": "Đồng ý",
        "common.clear": "Xóa hết",
        "common.error": "Lỗi",
        "common.checking": "Đang kiểm tra...",
        "common.not_found": "Không tìm thấy",
        # Dashboard
        "dashboard.title": "Tổng quan",
        "dashboard.refresh_status": "Làm mới trạng thái",
        "dashboard.checking_cli": "Đang kiểm tra Dreamina CLI...",
        "dashboard.cli_connection_lbl": "<b>Kết nối Dreamina CLI:</b>",
        "dashboard.auth_status_lbl": "<b>Trạng thái đăng nhập:</b>",
        "dashboard.exec_version_lbl": "<b>Đường dẫn / Phiên bản:</b>",
        "dashboard.account_credits_lbl": "<b>Tài khoản / Credit:</b>",
        "dashboard.metric.projects": "Tổng số dự án",
        "dashboard.metric.total_scenes": "Tổng phân cảnh",
        "dashboard.metric.completed": "Đã hoàn thành",
        "dashboard.metric.processing": "Đang xử lý",
        "dashboard.metric.pending": "Đang chờ",
        "dashboard.metric.failed": "Lỗi / Không rõ",
        "dashboard.metric.downloaded": "Đã tải & xác minh",
        "dashboard.projects_title": "Danh sách dự án",
        "dashboard.projects_hint": "Nhấp đúp vào dự án để mở trong Tạo Video hoặc Tạo Ảnh.",
        "dashboard.kind.image": "Ảnh",
        "dashboard.kind.video": "Video",
        "dashboard.project_item": (
            "[{kind}] {name}   —   {total} cảnh "
            "(Xong: {verified}, Đang chạy: {processing}, Lỗi: {failed})   |   {output_dir}"
        ),
        "dashboard.seedance_ready": "Seedance sẵn sàng",
        "dashboard.seedance_unverified": "Chưa xác minh Seedance",
        "dashboard.connected": "Đã kết nối ({seedance})",
        "dashboard.cli_not_found": "Không tìm thấy CLI",
        "dashboard.cli_not_configured": "Chưa cài đặt hoặc chưa cấu hình đường dẫn",
        "dashboard.authenticated": "Đã đăng nhập",
        "dashboard.account_detail": "{user} | Credit: {credits} | Gói: {tier}",
        "dashboard.signed_in": "Đã đăng nhập",
        "dashboard.not_signed_in": "Chưa đăng nhập",
        "dashboard.click_sign_in": "Nhấn 'Đăng nhập' để xác thực Dreamina CLI",
        # Studios (Video & Image)
        "studio.video.title": "Tạo Video (Seedance)",
        "studio.image.title": "Tạo Ảnh",
        "studio.tier.checking": "Gói tài khoản: Đang kiểm tra...",
        "studio.tier.not_signed_in": "Tài khoản: Chưa đăng nhập",
        "studio.tier.plan": "Gói: {tier}",
        "studio.new_project": "Dự án mới",
        "studio.rename": "Đổi tên",
        "studio.delete": "Xóa",
        "studio.open_canvas_web": "Mở Canvas Web",
        "studio.output_folder": "Thư mục xuất:",
        "studio.choose_folder": "Chọn thư mục...",
        "studio.refresh_models": "Tải lại Model CLI",
        "studio.import_prompts": "Nhập Prompt (TXT/CSV/JSON)",
        "studio.add_scene": "Thêm cảnh",
        "studio.remove_scene": "Xóa cảnh",
        "studio.table.scene": "Cảnh",
        "studio.table.prompt": "Prompt",
        "studio.table.model": "Model",
        "studio.table.settings": "Cấu hình",
        "studio.table.status": "Trạng thái",
        "studio.table.task_id": "Task ID",
        "studio.table.output_file": "File kết quả",
        "studio.editor_title": "Chỉnh sửa phân cảnh",
        "studio.editor_scene_title": "Cảnh {scene:03d} ({status})",
        "studio.prompt_label": "Prompt:",
        "studio.prompt_hint.image": "Nhập mô tả tạo ảnh cho phân cảnh đang chọn...",
        "studio.prompt_hint.video": "Nhập mô tả tạo video cho phân cảnh đang chọn...",
        "studio.cfg.image": "Cấu hình tạo Ảnh (từ CLI)",
        "studio.cfg.video": "Cấu hình tạo Video (từ CLI)",
        "studio.model_label": "Model:",
        "studio.mode_label": "Chế độ:",
        "studio.ratio_label": "Khung hình:",
        "studio.resolution_label": "Độ phân giải:",
        "studio.quality_label": "Chất lượng:",
        "studio.background_label": "Nền ảnh:",
        "studio.duration_label": "Thời lượng:",
        "studio.duration_suffix": " giây",
        "studio.count_label": "Số lượng:",
        "studio.credit_ceiling_label": "Giới hạn Credit:",
        "studio.credit_auto": "Tự động (--yes)",
        "studio.cap.loading_default": "Cấu hình model: đang tải từ CLI...",
        "studio.cap.loading": "Đang tải thông số model {media} từ Dreamina CLI...",
        "studio.cap.loaded": "Đã tải {count} model {media} từ CLI.",
        "studio.cap.none": "CLI không trả về model {media} nào.",
        "studio.cap.unavailable": "Không lấy được thông số CLI: {err}",
        "studio.media.image": "ảnh",
        "studio.media.video": "video",
        "studio.refs_group": "Ảnh tham chiếu (Dùng chung + Theo từng cảnh)",
        "studio.shared_refs_hdr": "Ảnh dùng chung (Nhân vật / Bối cảnh — áp dụng mọi cảnh):",
        "studio.add_shared": "Thêm ảnh chung...",
        "studio.clear_shared": "Xóa ảnh chung",
        "studio.scene_refs_hdr": "Ảnh riêng của cảnh (Cảnh này / gán theo số thứ tự):",
        "studio.add_scene_img": "Thêm ảnh cảnh...",
        "studio.clear_scene": "Xóa ảnh cảnh",
        "studio.auto_match": "Tự gán ảnh theo thứ tự Cảnh #...",
        "studio.scene_ref_first": "Thứ tự: Đặt ảnh riêng của cảnh trước ảnh dùng chung",
        "studio.scene_ref_first_tip": (
            "Bỏ chọn: [Ảnh dùng chung] rồi đến [Ảnh cảnh]. Tích chọn: [Ảnh cảnh] rồi đến [Ảnh dùng chung]."
        ),
        "studio.refs_unsupported": "Chế độ '{mode}' không hỗ trợ ảnh tham chiếu. Hãy chuyển sang {alt}.",
        "studio.refs_supported": "Chế độ '{mode}' hỗ trợ tối đa {max_refs} ảnh (Ảnh chung + Ảnh cảnh).",
        "studio.refs_supported_min": (
            "Chế độ '{mode}' hỗ trợ {min_refs}–{max_refs} ảnh (Ảnh chung + Ảnh cảnh). "
            "Thêm ít nhất {min_refs} ảnh hoặc chuyển về chế độ chỉ dùng chữ nếu không dùng ảnh tham chiếu."
        ),
        "studio.save_scene": "Lưu cảnh này",
        "studio.regenerate_scene": "Tạo lại cảnh lỗi",
        "studio.apply_pending": "Áp dụng cho tất cả PENDING",
        "studio.apply_all_pending_chk": "Tự động áp dụng cấu hình cho tất cả cảnh PENDING",
        "studio.apply_all_pending_tip": (
            "Cấu hình 1 lần để dùng cho mọi phân cảnh đang chờ (PENDING) trong dự án này. "
            "Cấu hình bên Tạo Video và Tạo Ảnh được lưu hoàn toàn độc lập với nhau."
        ),
        "studio.auto_duration_chk": "Thời lượng riêng & tự trích theo số Shot (1→5s, +2s/shot)",
        "studio.auto_duration_tip": (
            "Mỗi phân cảnh tự tính thời lượng riêng từ Shot 1..5 (5s, 7s, 9s, 11s, 13s) "
            "và không bị ghi đè khi cấu hình chung các thông số khác."
        ),
        "studio.start_batch": "Bắt đầu tạo hàng loạt",
        "studio.ref_tag.shared": "Chung",
        "studio.ref_tag.scene": "Cảnh",
        "studio.dlg.new_image_project": "Tạo dự án Ảnh mới",
        "studio.dlg.new_video_project": "Tạo dự án Video mới",
        "studio.dlg.project_name": "Tên dự án:",
        "studio.dlg.select_output": "Chọn thư mục lưu kết quả",
        "studio.dlg.rename_project": "Đổi tên dự án",
        "studio.dlg.new_project_name": "Tên dự án mới:",
        "studio.dlg.delete_project": "Xóa dự án",
        "studio.dlg.delete_project_confirm": "Xóa dự án '{name}' và toàn bộ lịch sử tác vụ cục bộ?",
        "studio.dlg.import_title": "Nhập danh sách Prompt",
        "studio.dlg.import_filter": "File Prompt (*.txt *.md *.markdown *.csv *.json);;File Markdown (*.md *.markdown);;Tất cả (*.*)",
        "studio.dlg.import_empty": "Không tìm thấy prompt hợp lệ trong file.",
        "studio.dlg.import_done": "Đã nhập {count} phân cảnh.",
        "studio.dlg.import_done_filtered": (
            "Đã nhập {count} phân cảnh.\n"
            "Đã tự động lọc {filtered} prompt cấu trúc video sang đúng mẫu Tạo Ảnh."
        ),
        "studio.dlg.import_failed": "Nhập file thất bại",
        "studio.dlg.add_scene_prompt": "Prompt:",
        "studio.dlg.paste_scenes_hint": (
            "Dán 1 prompt hoặc nhiều phân cảnh theo bố cục Scene 1 / Scene 2...\n"
            "Hệ thống sẽ tự tách thành đủ các phân cảnh riêng:"
        ),
        "studio.dlg.added_scenes_count": "Đã thêm {count} phân cảnh.",
        "studio.dlg.cannot_delete_title": "Không thể xóa",
        "studio.dlg.cannot_delete_running": "Không thể xóa phân cảnh đang chạy.",
        "studio.dlg.select_shared_imgs": "Chọn ảnh tham chiếu dùng chung (Nhân vật / Bối cảnh)",
        "studio.dlg.select_scene_imgs": "Chọn ảnh tham chiếu riêng cho cảnh",
        "studio.dlg.image_filter": "Ảnh (*.png *.jpg *.jpeg *.webp *.bmp);;Tất cả (*.*)",
        "studio.dlg.validation": "Kiểm tra dữ liệu",
        "studio.dlg.prompt_empty": "Prompt không được để trống.",
        "studio.dlg.too_many_refs_title": "Quá số ảnh tham chiếu",
        "studio.dlg.too_many_refs_body": (
            "Chế độ '{mode}' của model '{model}' chỉ cho phép tối đa {max_refs} ảnh tham chiếu, "
            "nhưng cảnh này đang có {total} ảnh."
        ),
        "studio.dlg.save_failed": "Lưu thất bại",
        "studio.dlg.applied_title": "Đã áp dụng cấu hình",
        "studio.dlg.applied_body": (
            "Đã cập nhật {count} cảnh PENDING sang {model} ({summary}) "
            "với {shared_count} ảnh tham chiếu dùng chung.\n"
            "Ảnh riêng của từng phân cảnh vẫn được giữ nguyên."
        ),
        "studio.dlg.applied_body_per_scene_dur": (
            "Đã cập nhật {count} cảnh PENDING sang {model} ({summary}) "
            "với {shared_count} ảnh tham chiếu dùng chung.\n"
            "Ảnh riêng và thời lượng riêng theo số Shot của từng cảnh vẫn được giữ nguyên."
        ),
        "studio.dlg.applied_over_limit": (
            "\n\nCảnh báo: có {count} cảnh vượt quá giới hạn tối đa {max_refs} ảnh của chế độ '{mode}'."
        ),
        "studio.dlg.nothing_gen_title": "Không có tác vụ nào",
        "studio.dlg.nothing_gen_body": "Không có phân cảnh nào đang ở trạng thái PENDING trong dự án.",
        # Auto-match dialog
        "automatch.title": "Tự gán ảnh tham chiếu theo số thứ tự Cảnh #",
        "automatch.intro": (
            "Ghép các ảnh đã tạo (vd: scene_001.png -> Cảnh 001) vào từng phân cảnh PENDING, "
            "đồng thời vẫn giữ nguyên bộ Ảnh dùng chung (nhân vật/bối cảnh) cho mọi cảnh."
        ),
        "automatch.source_group": "Nguồn ảnh",
        "automatch.from_project": "Từ dự án bên Tạo Ảnh (Khuyên dùng)",
        "automatch.no_image_projects": "Chưa có dự án Tạo Ảnh nào",
        "automatch.from_folder": "Từ thư mục ảnh trên máy",
        "automatch.folder_placeholder": "Chọn thư mục chứa scene_001.png, scene_002.png...",
        "automatch.options_group": "Tùy chọn ghép & thứ tự",
        "automatch.rule_label": "Quy tắc ghép:",
        "automatch.rule_scene_number": "Khớp đúng số thứ tự cảnh (scene_001 -> Cảnh 001)",
        "automatch.rule_sequential": "Ghép lần lượt theo thứ tự (ảnh 1 -> cảnh 1, ...)",
        "automatch.sync_shared": "Đồng bộ bộ Ảnh dùng chung hiện tại ({count} ảnh) vào các cảnh đã ghép",
        "automatch.include_failed": "Cập nhật cả các cảnh đang FAILED / CANCELLED",
        "automatch.switch_m2v": "Chuyển các cảnh PENDING từ 't2v' sang 'm2v' (hỗ trợ nhiều ảnh thành phần)",
        "automatch.select_folder_title": "Chọn thư mục chứa ảnh phân cảnh",
        "automatch.missing_source": "Thiếu nguồn ảnh",
        "automatch.missing_project_msg": "Vui lòng chọn một dự án bên Tạo Ảnh.",
        "automatch.missing_folder_title": "Thiếu thư mục",
        "automatch.missing_folder_msg": "Vui lòng chọn một thư mục ảnh.",
        "automatch.failed_title": "Tự gán ảnh thất bại",
        "automatch.complete_title": "Hoàn tất gán ảnh theo cảnh",
        "automatch.matched_count": "Đã ghép và cập nhật {count} phân cảnh.",
        "automatch.synced_shared": "Đã đồng bộ {count} ảnh tham chiếu dùng chung cho mỗi cảnh.",
        "automatch.unmatched": "Không tìm thấy ảnh tương ứng cho cảnh: {list}",
        "automatch.warnings_hdr": "Cảnh báo:",
        "automatch.more_warnings": "...và {count} cảnh báo khác.",
        # Generation Monitor
        "monitor.title": "Theo dõi tác vụ",
        "monitor.tab.image": "Theo dõi Tạo Ảnh",
        "monitor.tab.video": "Theo dõi Tạo Video",
        "monitor.all_images": "Tất cả dự án Ảnh",
        "monitor.all_videos": "Tất cả dự án Video",
        "monitor.queue_lbl": "Hàng đợi: {state}",
        "monitor.queue.idle": "Đang nghỉ",
        "monitor.queue.stopped_failed": "Đã dừng hẳn (Có cảnh lỗi)",
        "monitor.queue.stopped": "Đã dừng hẳn",
        "monitor.queue.paused": "Tạm dừng",
        "monitor.queue.running": "Đang chạy ({concurrency} luồng)",
        "monitor.project_lbl": "Dự án:",
        "monitor.status_lbl": "Trạng thái:",
        "monitor.all_projects": "Tất cả dự án",
        "monitor.all_statuses": "Tất cả",
        "monitor.start_queue": "Chạy hàng đợi",
        "monitor.pause": "Tạm dừng",
        "monitor.resume": "Tiếp tục",
        "monitor.stop_queue": "Dừng hẳn",
        "monitor.open_folder": "Mở thư mục xuất",
        "monitor.table.scene": "Cảnh",
        "monitor.table.prompt": "Prompt",
        "monitor.table.task_id": "Task ID",
        "monitor.table.status": "Trạng thái",
        "monitor.table.submitted": "Gửi lúc",
        "monitor.table.elapsed": "Thời gian",
        "monitor.table.action": "Gợi ý",
        "monitor.retry": "Thử lại mục chọn",
        "monitor.regenerate": "Tạo lại (Thủ công)",
        "monitor.retry_all_failed": "Thử lại tất cả lỗi",
        "monitor.preview.title": "Xem trước kết quả",
        "monitor.preview.empty": "Chọn một phân cảnh để xem ảnh hoặc video đã tải về máy.",
        "monitor.preview.not_ready": "Chưa có file kết quả trên máy (trạng thái: {status}).",
        "monitor.preview.missing_file": "Không tìm thấy file trên máy:\n{path}",
        "monitor.preview.open_file": "Mở file",
        "monitor.preview.copy_link": "Chép đường dẫn",
        "monitor.preview.copied": "Đã chép",
        "monitor.preview.play": "Phát",
        "monitor.preview.pause": "Tạm dừng",
        "monitor.redownload": "Tải lại file",
        "monitor.reconcile": "Đối soát UNKNOWN",
        "monitor.reset_unknown": "Đặt lại UNKNOWN -> PENDING",
        "monitor.cancel_job": "Hủy tác vụ",
        "monitor.view_error": "Xem chi tiết lỗi",
        "monitor.hint.retry_dl": "Thử tải lại",
        "monitor.hint.retry_err": "Thử lại / Xem lỗi",
        "monitor.hint.reconcile": "Cần đối soát",
        "monitor.hint.verified": "Đã xác minh",
        "monitor.hint.polling": "Đang theo dõi CLI",
        "monitor.dlg.retry_failed": "Thử lại thất bại",
        "monitor.dlg.no_failed_jobs": "Không có tác vụ lỗi (FAILED / UNKNOWN) nào để tạo lại.",
        "monitor.dlg.redownload_title": "Tải lại",
        "monitor.dlg.no_resource_id": "Tác vụ này chưa có resourceId từ server.",
        "monitor.dlg.download_failed": "Tải thất bại",
        "monitor.dlg.reconcile_title": "Đối soát",
        "monitor.dlg.select_unknown_reconcile": "Hãy chọn một tác vụ UNKNOWN để đối soát.",
        "monitor.dlg.reconcile_failed": "Đối soát thất bại",
        "monitor.dlg.reset_title": "Đặt lại UNKNOWN",
        "monitor.dlg.select_unknown_first": "Hãy chọn một tác vụ UNKNOWN trước.",
        "monitor.dlg.confirm_reset_title": "Xác nhận đặt lại thủ công",
        "monitor.dlg.confirm_reset_body": (
            "Bạn đã kiểm tra trên Dreamina Canvas rằng Cảnh {scene:03d} (task_id={task_id}) "
            "chưa từng chạy hoặc cần gửi lại từ đầu chưa?\nĐặt lại sẽ xóa task_id và đưa trạng thái về PENDING."
        ),
        "monitor.dlg.cancel_failed": "Hủy thất bại",
        "monitor.dlg.details_title": "Chi tiết Cảnh {scene:03d}",
        "monitor.dlg.details_body": (
            "Trạng thái: {status}\nTask ID: {task_id}\n"
            "Node ID: {node_id}\nResource ID: {resource_id}\n\n"
            "Chi tiết:\n{msg}"
        ),
        "monitor.dlg.no_error": "Không có lỗi nào được ghi nhận cho cảnh này.",
        # Settings
        "settings.title": "Cài đặt",
        "settings.cli_path_placeholder": "Tự động tìm dreamina-canvas.exe",
        "settings.auto_detect": "Tự động tìm",
        "settings.cli_path_row": "Đường dẫn Dreamina CLI:",
        "settings.test_connection": "Kiểm tra kết nối",
        "settings.status_row": "Trạng thái CLI & Đăng nhập:",
        "settings.language_row": "Ngôn ngữ / Language:",
        "settings.concurrency_row": "Số luồng chạy song song:",
        "settings.polling_row": "Chu kỳ kiểm tra:",
        "settings.timeout_row": "Timeout CLI:",
        "settings.seconds_suffix": " giây",
        "settings.output_dir_row": "Thư mục tải mặc định:",
        "settings.open_logs": "Mở thư mục Log",
        "settings.logging_row": "Mức ghi Log:",
        "settings.save_btn": "Lưu cài đặt",
        "settings.saved_title": "Đã lưu cài đặt",
        "settings.saved_body": "Cấu hình đã được lưu và áp dụng.",
        "settings.browse_cli_title": "Chọn file dreamina-canvas.exe",
        "settings.browse_cli_filter": "File thực thi (*.exe);;Tất cả (*.*)",
        "settings.auto_detect_failed": "Tự động tìm thất bại",
        "settings.browse_output_title": "Chọn thư mục tải mặc định",
        # Auth Dialog
        "auth.title": "Đăng nhập Dreamina CLI",
        "auth.header": "Xác thực chính thức Dreamina",
        "auth.starting": "Đang khởi tạo phiên đăng nhập Dreamina chính thức...",
        "auth.open_page": "Mở trang xác thực",
        "auth.copy_link": "Sao chép liên kết",
        "auth.signed_in": "Đã đăng nhập vào Dreamina CLI.",
        "auth.unexpected": "Phản hồi đăng nhập không xác định: {status}",
        "auth.failed": "Đăng nhập thất bại: {err}",
        "auth.challenge_hint": (
            "Trình duyệt sẽ tự động mở trang xác thực Dreamina.\n"
            "Hãy kiểm tra mã bên dưới trùng khớp với trang web và xác nhận đăng nhập (chờ tối đa 5 phút):"
        ),
        "auth.user_code": "Mã xác nhận: {code}",
        "auth.complete": "Xác thực thành công!",
        "auth.cancelling": "Đang hủy...",
        "auth.timeout": "Hết thời gian chờ đăng nhập sau 5 phút. Vui lòng thử lại.",
        "auth.expired": "Liên kết xác thực đã hết hạn. Vui lòng bấm Đăng nhập lại.",
        "auth.logout_title": "Đăng xuất Dreamina CLI",
        "auth.logout_confirm": (
            "Đăng xuất khỏi tài khoản Dreamina CLI hiện tại?\n"
            "Bạn sẽ cần đăng nhập lại trước khi gửi hoặc theo dõi tác vụ."
        ),
        "auth.logout_failed": "Đăng xuất thất bại",
    },
}


def tr(key: str, *, lang: str | None = None, **kwargs: Any) -> str:
    """Translate key for the active or requested language, falling back to English."""
    target = normalize_language(lang) if lang is not None else _CURRENT_LANGUAGE
    table = TRANSLATIONS.get(target) or TRANSLATIONS["en"]
    template = table.get(key) or TRANSLATIONS["en"].get(key) or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template
