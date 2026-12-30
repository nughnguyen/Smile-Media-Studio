from __future__ import annotations

import asyncio
from pathlib import Path

# Platform -> (login URL, session cookie names that prove sign-in, cookie domain fragment)
SOCIAL_PLATFORMS = {
    "tiktok": (
        "https://www.tiktok.com/login",
        ("sessionid", "sessionid_ss", "sid_tt", "sid_guard", "uid_tt", "uid_tt_ss"),
        "tiktok.com",
    ),
    "instagram": (
        "https://www.instagram.com/accounts/login/",
        ("sessionid", "ds_user_id"),
        "instagram.com",
    ),
    "x": (
        "https://x.com/login",
        ("auth_token", "ct0"),
        "x.com",
    ),
    "facebook_personal": (
        "https://www.facebook.com/login",
        ("c_user", "xs"),
        "facebook.com",
    ),
}


async def capture_social_login(
    platform: str,
    profile_dir: str | Path,
    chrome_executable: str | Path | None = None,
    timeout_sec: float = 300.0,
) -> dict:
    """Open a visible Chrome profile, wait for the user to sign in, then
    capture the platform session cookies automatically (same idea as CDP
    Network.getCookies cookie sync). Returns {"cookies": {...}, "handle": str}.
    """
    if platform not in SOCIAL_PLATFORMS:
        raise ValueError("Nền tảng chưa được hỗ trợ đăng nhập bằng Chrome.")
    url, session_names, domain_fragment = SOCIAL_PLATFORMS[platform]
    profile = Path(profile_dir)
    profile.mkdir(parents=True, exist_ok=True)

    from patchright.async_api import async_playwright

    launch_kwargs: dict = {
        "user_data_dir": str(profile),
        "headless": False,
        "args": ["--no-first-run", "--disable-blink-features=AutomationControlled"],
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
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout_sec
            while loop.time() < deadline:
                if not context.pages:
                    break
                cookies = await context.cookies()
                jar = {
                    str(c["name"]): str(c["value"])
                    for c in cookies
                    if domain_fragment in str(c.get("domain", "")) and c.get("value")
                }
                if any(name in jar for name in session_names):
                    handle = ""
                    if platform == "tiktok":
                        try:
                            handle = await context.pages[-1].evaluate(
                                """async () => {
                                  try {
                                    const r = await fetch('https://www.tiktok.com/passport/web/account/info/', {credentials: 'include'});
                                    const j = await r.json();
                                    const d = (j && j.data) || {};
                                    return d.username || d.unique_id || d.screen_name || '';
                                  } catch (_) { return ''; }
                                }"""
                            ) or ""
                        except Exception:
                            handle = ""
                    return {"cookies": jar, "handle": str(handle).strip()}
                await asyncio.sleep(2.5)
            raise TimeoutError(
                "Hết thời gian chờ đăng nhập. Hãy đăng nhập xong trong cửa sổ Chrome rồi thử lại."
            )
        finally:
            try:
                await context.close()
            except Exception:
                pass
