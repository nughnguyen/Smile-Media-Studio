from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import unicodedata

"""Browser-automation posting for platforms without a posting API.

Opens the account's own Chrome profile (already signed in), uploads the
clip through the platform's web upload page, fills the caption and clicks
Post — the same clicks the user would make. Scheduling is handled by the
app: it waits until the planned time, then runs this.
"""

UPLOAD_URLS = {
    "tiktok": "https://www.tiktok.com/tiktokstudio/upload?lang=vi-VN",
    "instagram": "https://www.instagram.com/",
    "x": "https://x.com/compose/post",
    "facebook_personal": "https://www.facebook.com/",
}


async def _click_first(page, selectors: list[str], timeout: int = 8000) -> bool:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() > 0:
                await loc.click(timeout=timeout)
                return True
        except Exception:
            continue
    return False


async def _fill_caption(page, selectors: list[str], caption: str) -> bool:
    if not caption:
        return True
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() == 0:
                continue
            await loc.click(timeout=6000)
            await page.keyboard.press("Control+A")
            await page.keyboard.type(caption, delay=8)
            return True
        except Exception:
            continue
    return False


async def _set_file(page, file_path: Path, timeout_sec: float = 60.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_sec
    while loop.time() < deadline:
        inputs = page.locator("input[type='file']")
        for i in range(await inputs.count()):
            try:
                await inputs.nth(i).set_input_files(str(file_path), timeout=8000)
                return
            except Exception:
                continue
        await asyncio.sleep(1.5)
    raise RuntimeError("Không tìm thấy ô tải video trên trang đăng. Giao diện nền tảng có thể đã đổi.")


async def _wait_upload_ready(page, platform: str, timeout_sec: float = 600.0) -> None:
    """Wait until upload progress disappears / post button becomes enabled."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_sec
    while loop.time() < deadline:
        try:
            busy = await page.evaluate(
                """() => {
                  const txt = document.body ? document.body.innerText : '';
                  return /uploading|đang tải lên|processing|đang xử lý/i.test(txt)
                    && !/uploaded|đã tải lên|ready to post|sẵn sàng đăng/i.test(txt);
                }"""
            )
        except Exception:
            busy = False
        if not busy:
            # Give the platform a moment to finish processing checks.
            await asyncio.sleep(3)
            return
        await asyncio.sleep(4)
    raise RuntimeError("Tải video lên quá lâu, chưa sẵn sàng để đăng.")


def _normalize_editor_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text or "").split())


def _tiktok_upload_complete(text: str) -> bool:
    normalized = (text or "").lower().translate({0xFF08: 40, 0xFF09: 41})
    return "uploaded (" in normalized or "uploaded(" in normalized or "đã tải lên" in normalized


async def _tiktok_post_button(page):
    # Observed on TikTok Studio: the real submit control is the footer button
    # with this data-e2e. A broad text selector also matches a sidebar control.
    post = page.locator("button[data-e2e='post_video_button']")
    if await post.count() == 0:
        post = page.locator("button:visible:has-text('Đăng')")
    return post.first if await post.count() else None


async def _wait_until(publish_at: datetime | None) -> None:
    if publish_at is None:
        return
    while True:
        remaining = (publish_at - datetime.now(timezone.utc)).total_seconds()
        if remaining <= 0:
            return
        await asyncio.sleep(min(remaining, 20))


async def _tiktok_native_schedule(page, publish_at: datetime) -> bool:
    """Use TikTok Studio's own Schedule option when available."""
    try:
        toggle = page.get_by_text("Schedule", exact=True)
        if await toggle.count() == 0:
            toggle = page.get_by_text("Lên lịch", exact=True)
        if await toggle.count() == 0:
            return False
        await toggle.first.click(timeout=5000)
        await asyncio.sleep(1)
        local = publish_at.astimezone()
        inputs = page.locator("input[type='text']:visible, input:not([type='file']):visible")
        filled = 0
        for i in range(await inputs.count()):
            value = await inputs.nth(i).input_value()
            if ":" in value and len(value) <= 8:
                await inputs.nth(i).fill(local.strftime("%H:%M"))
                filled += 1
            elif "/" in value or "-" in value:
                await inputs.nth(i).fill(local.strftime("%Y-%m-%d"))
                filled += 1
        return filled > 0
    except Exception:
        return False


async def _publish_tiktok(page, path: Path, caption: str, privacy: str,
                          publish_at: datetime | None = None) -> str:
    body = await page.locator("body").inner_text(timeout=10000)
    if "wasn't saved" in body.lower() and "continue editing" in body.lower():
        if path.name.lower() not in body.lower():
            raise RuntimeError("TikTok có bản nháp chưa lưu khác. Đã dừng để không ghi đè bản nháp.")
        resume = page.get_by_role("button", name="Continue", exact=True)
        if await resume.count() == 0:
            raise RuntimeError("Không khôi phục được bản nháp TikTok. Bài chưa được đăng.")
        await resume.first.click(timeout=5000)
        await asyncio.sleep(2)

    body = await page.locator("body").inner_text(timeout=10000)
    if not _tiktok_upload_complete(body) or "something went wrong" in body.lower():
        inputs = page.locator("input[type='file']")
        if await inputs.count() == 0:
            raise RuntimeError("Không tìm thấy ô tải video của TikTok. Bài chưa được đăng.")
        await inputs.first.set_input_files(str(path), timeout=30000)

    deadline = asyncio.get_running_loop().time() + 60
    while asyncio.get_running_loop().time() < deadline:
        body = await page.locator("body").inner_text(timeout=10000)
        lower = body.lower()
        if "something went wrong" in lower or "re-upload this file" in lower:
            raise RuntimeError("TikTok báo tải video lỗi. Bài chưa được đăng; hãy tải lại clip trong hồ sơ Chrome.")
        post = await _tiktok_post_button(page)
        if _tiktok_upload_complete(body) and post is not None and await post.is_enabled():
            break
        await asyncio.sleep(2)
    else:
        screenshot = Path("storage") / "browser_publish_tiktok_upload_timeout.png"
        try:
            screenshot.parent.mkdir(parents=True, exist_ok=True)
            await page.screenshot(path=str(screenshot), full_page=True)
        except Exception:
            screenshot = Path("(không chụp được ảnh)")
        raise RuntimeError(f"TikTok chưa báo tải video hoàn tất sau 60 giây. Bài chưa được đăng. Ảnh chẩn đoán: {screenshot}")

    got_it = page.get_by_role("button", name="Got it", exact=True)
    if await got_it.count() and await got_it.first.is_visible():
        await got_it.first.click(timeout=5000)
        await asyncio.sleep(0.5)
    dialog = page.get_by_role("dialog")
    if await dialog.count():
        try:
            dialog_text = (await dialog.first.inner_text(timeout=1000)).lower()
        except Exception:
            dialog_text = ""
        if "automatic content checks" in dialog_text:
            cancel = dialog.first.get_by_role("button", name="Cancel", exact=True)
            if await cancel.count() and await cancel.first.is_visible():
                await cancel.first.click(timeout=5000)

    editor = page.locator("div.public-DraftEditor-content[contenteditable='true']")
    if await editor.count() == 0:
        editor = page.locator("div[contenteditable='true']")
    if await editor.count() == 0 or not await editor.first.is_visible():
        raise RuntimeError("Không tìm thấy ô Description của TikTok. Bài chưa được đăng.")
    field = editor.first
    await field.click(timeout=5000)
    await page.keyboard.press("Control+A")
    await page.keyboard.press("Backspace")
    await page.keyboard.insert_text(caption)
    await asyncio.sleep(0.5)
    actual_caption = await field.text_content() or ""
    if _normalize_editor_text(actual_caption) != _normalize_editor_text(caption):
        raise RuntimeError("Caption trong ô Description không khớp caption lịch. Bài chưa được đăng.")

    visibility_options = {
        "everyone": "Everyone",
        "friends": "Friends",
        "only_you": "Only you",
    }
    target_visibility = visibility_options.get(privacy)
    if target_visibility is None:
        raise RuntimeError("Chế độ quyền riêng tư của lịch không hợp lệ. Bài chưa được đăng.")

    privacy_label = page.get_by_text("Who can see this post", exact=True)
    if await privacy_label.count() == 0:
        raise RuntimeError("Không tìm thấy mục quyền xem của TikTok. Bài chưa được đăng.")
    body = await page.locator("body").inner_text(timeout=10000)
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    try:
        privacy_index = lines.index("Who can see this post")
    except ValueError as exc:
        raise RuntimeError("Không đọc được mục quyền xem của TikTok. Bài chưa được đăng.") from exc
    current_visibility = lines[privacy_index + 1] if privacy_index + 1 < len(lines) else ""
    if current_visibility != target_visibility:
        current = page.get_by_text(current_visibility, exact=True)
        if current_visibility not in visibility_options.values() or await current.count() == 0:
            raise RuntimeError("Không nhận diện được quyền xem hiện tại của TikTok. Bài chưa được đăng.")
        await current.first.click(timeout=5000)
        target_option = page.get_by_text(target_visibility, exact=True)
        if await target_option.count() == 0:
            raise RuntimeError(f"TikTok không đưa ra lựa chọn {target_visibility}. Bài chưa được đăng.")
        await target_option.first.click(timeout=5000)
        await asyncio.sleep(0.5)
        body = await page.locator("body").inner_text(timeout=10000)
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        privacy_index = lines.index("Who can see this post") if "Who can see this post" in lines else -1
        current_visibility = lines[privacy_index + 1] if privacy_index >= 0 and privacy_index + 1 < len(lines) else ""
    if current_visibility != target_visibility:
        raise RuntimeError(f"Không xác minh được quyền {target_visibility} trên TikTok. Bài chưa được đăng.")

    scheduled_native = False
    if publish_at is not None and (publish_at - datetime.now(timezone.utc)).total_seconds() > 600:
        scheduled_native = await _tiktok_native_schedule(page, publish_at)
    if not scheduled_native:
        # Uploaded and filled early: hold the tab, click Post at post time.
        await _wait_until(publish_at)
    post = await _tiktok_post_button(page)
    if post is None or not await post.is_enabled():
        raise RuntimeError("Nút Post của TikTok chưa bật. Bài chưa được đăng.")
    await post.click(timeout=10000)
    deadline = asyncio.get_running_loop().time() + 45
    while asyncio.get_running_loop().time() < deadline:
        body = (await page.locator("body").inner_text(timeout=10000)).lower()
        if any(marker in body for marker in (
            "your video is being uploaded", "video is being processed", "post uploaded",
            "video posted", "đang tải video", "đã đăng", "đang xử lý video",
        )):
            return "browser:tiktok:scheduled" if scheduled_native else "browser:tiktok:posted"
        if "something went wrong" in body:
            raise RuntimeError("TikTok báo lỗi sau khi bấm Post. Không tự thử lại để tránh đăng trùng.")
        if "/tiktokstudio/upload" not in page.url:
            return "browser:tiktok:scheduled" if scheduled_native else "browser:tiktok:posted"
        await asyncio.sleep(1)
    screenshot = Path("storage") / "browser_publish_tiktok_post_unconfirmed.png"
    try:
        screenshot.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(screenshot), full_page=True)
    except Exception:
        screenshot = Path("(không chụp được ảnh)")
    raise RuntimeError(f"Đã bấm Post nhưng TikTok không xác nhận kết quả. Không tự thử lại để tránh đăng trùng. Ảnh chẩn đoán: {screenshot}")


async def publish_via_browser(
    platform: str,
    profile_dir: str | Path,
    chrome_executable: str | Path | None,
    file_path: str | Path,
    caption: str,
    privacy: str = "only_you",
    publish_at: datetime | None = None,
) -> str:
    if platform not in UPLOAD_URLS:
        raise ValueError("Nền tảng chưa hỗ trợ đăng bằng trình duyệt.")
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Không thấy tệp video: {path}")

    from patchright.async_api import async_playwright

    launch_kwargs: dict = {
        "user_data_dir": str(profile_dir),
        "headless": False,
        "args": ["--no-first-run", "--disable-blink-features=AutomationControlled",
                 "--window-size=1180,860", "--disable-notifications", "--disable-translate"],
    }
    if chrome_executable:
        launch_kwargs["executable_path"] = str(chrome_executable)

    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(**launch_kwargs)
        try:
            await context.grant_permissions([], origin="https://www.facebook.com")
        except Exception:
            pass
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(UPLOAD_URLS[platform], wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(3)
            if "/login" in page.url:
                raise RuntimeError("Phiên đăng nhập đã hết hạn. Hãy đăng nhập lại tài khoản này trong app.")

            if platform == "tiktok":
                return await _publish_tiktok(page, path, caption, privacy, publish_at)

            if platform == "instagram":
                await _click_first(page, [
                    "svg[aria-label='New post']", "svg[aria-label='Bài viết mới']",
                    "a[href*='/create/']", "[role='link']:has-text('Create')",
                    "[role='link']:has-text('Tạo')",
                ])
                await asyncio.sleep(2)
            elif platform == "facebook_personal":
                await _click_first(page, [
                    "[aria-label='Photo/video']", "[aria-label='Ảnh/video']",
                    "span:has-text('Photo/video')", "span:has-text('Ảnh/video')",
                ])
                await asyncio.sleep(2)

            await _set_file(page, path)
            await asyncio.sleep(4)

            if platform == "instagram":
                # Crop step -> Next, filter step -> Next, then caption.
                for _ in range(2):
                    if await _click_first(page, [
                        "div[role='button']:has-text('Next')",
                        "div[role='button']:has-text('Tiếp')",
                    ], timeout=6000):
                        await asyncio.sleep(2)
                await _fill_caption(page, [
                    "div[aria-label='Write a caption...']",
                    "div[aria-label='Viết chú thích...']",
                    "textarea[aria-label*='caption' i]",
                ], caption)
                await _wait_upload_ready(page, platform)
                await _wait_until(publish_at)
                posted = await _click_first(page, [
                    "div[role='button']:has-text('Share')",
                    "div[role='button']:has-text('Chia sẻ')",
                ], timeout=10000)
            elif platform == "tiktok":
                await _fill_caption(page, [
                    "div[contenteditable='true'][data-e2e='caption-input']",
                    ".caption-editor div[contenteditable='true']",
                    "div[contenteditable='true']",
                ], caption)
                await _wait_upload_ready(page, platform)
                await _wait_until(publish_at)
                posted = await _click_first(page, [
                    "button[data-e2e='post_video_button']",
                    "button:has-text('Post')",
                    "button:has-text('Đăng')",
                ], timeout=10000)
                if posted:
                    await asyncio.sleep(2)
                    await _click_first(page, [
                        "button:has-text('Post now')",
                        "button:has-text('Đăng ngay')",
                        "button:has-text('Continue')",
                        "button:has-text('Tiếp tục')",
                    ], timeout=4000)
            elif platform == "x":
                await _fill_caption(page, [
                    "div[data-testid='tweetTextarea_0']",
                    "div[contenteditable='true'][role='textbox']",
                ], caption)
                await _wait_upload_ready(page, platform)
                await _wait_until(publish_at)
                posted = await _click_first(page, [
                    "button[data-testid='tweetButton']",
                    "button[data-testid='tweetButtonInline']",
                ], timeout=10000)
            else:  # facebook_personal
                await _fill_caption(page, [
                    "div[aria-label*=\"What's on your mind\" i]",
                    "div[aria-label*='Bạn đang nghĩ gì' i]",
                    "div[aria-label*='bạn đang nghĩ gì' i]",
                    "div[role='dialog'] div[contenteditable='true'][role='textbox']",
                    "div[contenteditable='true'][role='textbox']",
                ], caption)
                await _wait_upload_ready(page, platform)
                await _wait_until(publish_at)
                posted = False
                # Facebook composer: sometimes a Next/Tiếp step appears first,
                # and the Post/Đăng button stays disabled while processing.
                for _attempt in range(30):
                    if await _click_first(page, [
                        "div[aria-label='Next'][role='button']:not([aria-disabled='true'])",
                        "div[aria-label='Tiếp'][role='button']:not([aria-disabled='true'])",
                    ], timeout=3000):
                        await asyncio.sleep(2)
                        continue
                    if await _click_first(page, [
                        "div[aria-label='Post'][role='button']:not([aria-disabled='true'])",
                        "div[aria-label='Đăng'][role='button']:not([aria-disabled='true'])",
                        "div[role='dialog'] div[role='button']:has-text('Đăng'):not([aria-disabled='true'])",
                        "div[role='dialog'] div[role='button']:has-text('Post'):not([aria-disabled='true'])",
                    ], timeout=5000):
                        posted = True
                        break
                    await asyncio.sleep(4)

            if not posted:
                raise RuntimeError("Không bấm được nút Đăng. Giao diện nền tảng có thể đã đổi hoặc cần xử lý thủ công.")
            await asyncio.sleep(6)
            return f"browser:{platform}"
        finally:
            try:
                await context.close()
            except Exception:
                pass
