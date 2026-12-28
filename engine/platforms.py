from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PlatformCapability:
    key: str
    label: str
    automated_publishing: bool
    setup: str


PLATFORMS: dict[str, PlatformCapability] = {
    "facebook_page": PlatformCapability(
        "facebook_page", "Facebook Fanpage", True,
        "Cần Page access token và quyền pages_manage_posts, pages_read_engagement, pages_show_list.",
    ),
    "tiktok": PlatformCapability(
        "tiktok", "TikTok", False,
        "Cần app Content Posting API, OAuth video.publish và audit của TikTok; chưa bật trong bản này.",
    ),
    "instagram": PlatformCapability(
        "instagram", "Instagram", False,
        "Chỉ hỗ trợ tài khoản Professional qua API được duyệt; chưa cấu hình OAuth.",
    ),
    "x": PlatformCapability(
        "x", "X", False,
        "Cần ứng dụng API X và gói quyền phù hợp; chưa cấu hình credentials.",
    ),
    "facebook_personal": PlatformCapability(
        "facebook_personal", "Facebook cá nhân", False,
        "Meta không cung cấp luồng đăng video cá nhân tự động qua Page API; không tự động hóa bằng cookie.",
    ),
}


def platform_capabilities() -> tuple[PlatformCapability, ...]:
    return tuple(PLATFORMS.values())


def require_automated_publisher(platform: str) -> PlatformCapability:
    capability = PLATFORMS.get(platform)
    if capability is None:
        raise ValueError("Nền tảng chưa được hỗ trợ.")
    if not capability.automated_publishing:
        raise ValueError(capability.setup)
    return capability
