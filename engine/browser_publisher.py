from __future__ import annotations

import asyncio
from pathlib import Path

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


async def publish_via_browser(
    platform: str,
    profile_dir: str | Path,
    chrome_executable: str | Path | None,
    file_path: str | Path,
    caption: str,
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
                 "--window-size=1180,860"],
    }
    if chrome_executable:
        launch_kwargs["executable_path"] = str(chrome_executable)

    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(**launch_kwargs)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(UPLOAD_URLS[platform], wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(3)
            if "/login" in page.url:
                raise RuntimeError("Phiên đăng nhập đã hết hạn. Hãy đăng nhập lại tài khoản này trong app.")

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
                posted = await _click_first(page, [
                    "button[data-testid='tweetButton']",
                    "button[data-testid='tweetButtonInline']",
                ], timeout=10000)
            else:  # facebook_personal
                await _fill_caption(page, [
                    "div[aria-label*=\"What's on your mind\" i]",
                    "div[aria-label*='Bạn đang nghĩ gì' i]",
                    "div[contenteditable='true'][role='textbox']",
                ], caption)
                await _wait_upload_ready(page, platform)
                posted = await _click_first(page, [
                    "div[aria-label='Post'][role='button']",
                    "div[aria-label='Đăng'][role='button']",
                    "span:has-text('Post')",
                    "span:has-text('Đăng')",
                ], timeout=10000)

            if not posted:
                raise RuntimeError("Không bấm được nút Đăng. Giao diện nền tảng có thể đã đổi hoặc cần xử lý thủ công.")
            await asyncio.sleep(6)
            return f"browser:{platform}"
        finally:
            try:
                await context.close()
            except Exception:
                pass
