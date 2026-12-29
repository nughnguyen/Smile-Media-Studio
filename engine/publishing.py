from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import shutil
from typing import Any, Callable
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlmodel import select

from core.config import StudioConfig
from core.crypto import CryptoManager
from core.database import Database, MediaAsset, PublisherAccount, ScheduledPost, utc_now

try:
    VN = ZoneInfo("Asia/Ho_Chi_Minh")
except ZoneInfoNotFoundError:
    # Windows may not include the IANA timezone database. Vietnam uses UTC+7.
    VN = timezone(timedelta(hours=7), name="Asia/Ho_Chi_Minh")
GRAPH_VERSION = "v27.0"


def evenly_spaced_schedule_days(start: date, end: date, count: int) -> list[date]:
    """Spread posts over the inclusive date range; every media item gets a unique day."""
    if end < start:
        raise ValueError("Ngày kết thúc phải từ ngày bắt đầu trở đi.")
    if count < 1:
        return []
    days = (end - start).days + 1
    if count > days:
        raise ValueError("Khoảng ngày không đủ để xếp mỗi video vào một ngày riêng.")
    if count == 1:
        return [start]
    # Quantile spacing, with endpoints included and no duplicate day indices.
    indices = [round(i * (days - 1) / (count - 1)) for i in range(count)]
    return [start + timedelta(days=index) for index in indices]


class FacebookPagePublisher:
    """Official Meta Graph API Page Reel publisher. Tokens are supplied decrypted in memory only."""

    def __init__(self, access_token: str, *, timeout: float = 60.0) -> None:
        self._token = access_token
        self._base = f"https://graph.facebook.com/{GRAPH_VERSION}"
        self._timeout = timeout

    def _post(self, endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        response = httpx.post(
            f"{self._base}/{endpoint.lstrip('/')}",
            data=data,
            headers={"Authorization": f"Bearer {self._token}"},
            timeout=self._timeout,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("Meta trả về dữ liệu không hợp lệ.") from exc
        if response.is_error or payload.get("error"):
            detail = payload.get("error", {}).get("message") or f"HTTP {response.status_code}"
            raise RuntimeError(f"Meta từ chối yêu cầu: {detail}")
        return payload

    @classmethod
    def verify_page(cls, page_id: str, token: str) -> str:
        response = httpx.get(
            f"https://graph.facebook.com/{GRAPH_VERSION}/{page_id}",
            params={"fields": "id,name"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=25.0,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("Meta trả về dữ liệu không hợp lệ.") from exc
        if response.is_error or payload.get("error"):
            detail = payload.get("error", {}).get("message") or f"HTTP {response.status_code}"
            raise RuntimeError(f"Không xác thực được Fanpage: {detail}")
        if str(payload.get("id")) != page_id or not payload.get("name"):
            raise RuntimeError("Token không truy cập được Fanpage có ID này.")
        return str(payload["name"])

    def schedule_reel(self, page_id: str, file_path: Path, caption: str, publish_at: datetime, on_video_started: Callable[[str], None] | None = None) -> str:
        if publish_at.tzinfo is None:
            publish_at = publish_at.replace(tzinfo=VN)
        if publish_at.astimezone(timezone.utc) < datetime.now(timezone.utc) + timedelta(minutes=10):
            raise ValueError("Facebook cần lịch đăng cách hiện tại ít nhất 10 phút.")
        if not file_path.is_file() or file_path.stat().st_size == 0:
            raise FileNotFoundError("Không tìm thấy video đã chọn.")

        session = self._post(f"{page_id}/video_reels", {"upload_phase": "start"})
        video_id, upload_url = session.get("video_id"), session.get("upload_url")
        if not video_id or not upload_url:
            raise RuntimeError("Meta không trả về phiên tải video.")
        if on_video_started:
            on_video_started(str(video_id))
        size = file_path.stat().st_size
        with file_path.open("rb") as stream:
            upload = httpx.post(
                upload_url,
                headers={
                    "Authorization": f"OAuth {self._token}",
                    "offset": "0",
                    "file_size": str(size),
                    "Content-Length": str(size),
                    "Content-Type": "application/octet-stream",
                },
                content=stream,
                timeout=max(self._timeout, 900.0),
            )
        try:
            upload_result = upload.json()
        except ValueError as exc:
            raise RuntimeError("Meta trả về kết quả tải video không hợp lệ.") from exc
        if upload.is_error or upload_result.get("success") is False or upload_result.get("error"):
            detail = upload_result.get("error", {}).get("message") or f"HTTP {upload.status_code}"
            raise RuntimeError(f"Tải video lên Meta thất bại: {detail}")
        self._post(
            f"{page_id}/video_reels",
            {
                "upload_phase": "finish",
                "video_id": str(video_id),
                "video_state": "SCHEDULED",
                "scheduled_publish_time": str(int(publish_at.timestamp())),
                "description": caption,
            },
        )
        return str(video_id)


class PublishingService:
    def __init__(self, config: StudioConfig, db: Database, crypto: CryptoManager) -> None:
        self.config = config
        self.db = db
        self.crypto = crypto
        self.media_dir = config.storage_path / "publishing_media"
        self.media_dir.mkdir(parents=True, exist_ok=True)

    def import_videos(self, paths: list[str]) -> tuple[int, int, list[str]]:
        imported, duplicates, rejected = 0, 0, []
        for raw_path in paths:
            source = Path(raw_path)
            if source.suffix.lower() not in {".mp4", ".mov"} or not source.is_file() or source.stat().st_size <= 0:
                rejected.append(source.name)
                continue
            digest = sha256()
            with source.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            checksum = digest.hexdigest()
            with self.db.session() as session:
                existing = session.exec(select(MediaAsset).where(MediaAsset.sha256 == checksum)).first()
                if existing:
                    duplicates += 1
                    continue
                asset_id = uuid4().hex
                destination = self.media_dir / f"{asset_id}{source.suffix.lower()}"
                try:
                    shutil.copy2(source, destination)
                    session.add(MediaAsset(file_path=str(destination), file_name=source.name, file_size=destination.stat().st_size, sha256=checksum))
                    session.commit()
                    imported += 1
                except Exception:
                    destination.unlink(missing_ok=True)
                    raise
        return imported, duplicates, rejected

    def list_data(self) -> tuple[list[MediaAsset], list[PublisherAccount], list[ScheduledPost]]:
        with self.db.session() as session:
            return (
                session.exec(select(MediaAsset).order_by(MediaAsset.added_at.desc())).all(),
                session.exec(select(PublisherAccount).order_by(PublisherAccount.display_name)).all(),
                session.exec(select(ScheduledPost).order_by(ScheduledPost.scheduled_at)).all(),
            )

    def connect_facebook_page(self, page_id: str, token: str) -> PublisherAccount:
        page_id, token = page_id.strip(), token.strip()
        if not page_id.isdigit() or len(page_id) < 5:
            raise ValueError("Page ID cần là chuỗi số của Fanpage.")
        if not 20 <= len(token) <= 8192:
            raise ValueError("Page access token không hợp lệ.")
        name = FacebookPagePublisher.verify_page(page_id, token)
        with self.db.session() as session:
            account = session.exec(select(PublisherAccount).where(PublisherAccount.platform == "facebook_page", PublisherAccount.platform_id == page_id)).first()
            if account is None:
                account = PublisherAccount(platform="facebook_page", platform_id=page_id, display_name=name, access_token_enc=self.crypto.encrypt(token) or "")
            else:
                account.display_name = name
                account.access_token_enc = self.crypto.encrypt(token) or ""
            session.add(account)
            session.commit()
            session.refresh(account)
            return account

    def save_browser_profile_account(
        self, platform: str, platform_id: str, display_name: str, profile_dir: str,
        cookies: dict | None = None,
    ) -> PublisherAccount:
        """Store an isolated Chrome profile plus its captured session cookies (encrypted)."""
        if platform not in {"tiktok", "instagram", "x", "facebook_personal"}:
            raise ValueError("Chọn một nền tảng cá nhân hoặc mạng xã hội được hỗ trợ.")
        with self.db.session() as session:
            account = session.exec(
                select(PublisherAccount).where(
                    PublisherAccount.platform == platform,
                    PublisherAccount.platform_id == platform_id,
                )
            ).first()
            if account is None:
                account = PublisherAccount(
                    platform=platform,
                    platform_id=platform_id,
                    display_name=display_name.strip() or platform,
                    access_token_enc=(self.crypto.encrypt_json(cookies) or "") if cookies else "",
                    auth_mode="chrome_cookie" if cookies else "chrome_profile",
                    profile_dir=profile_dir,
                )
            else:
                account.display_name = display_name.strip() or platform
                if cookies:
                    account.access_token_enc = self.crypto.encrypt_json(cookies) or ""
                    account.auth_mode = "chrome_cookie"
                account.profile_dir = profile_dir
            session.add(account)
            session.commit()
            session.refresh(account)
            return account

    def schedule(
        self, media_ids: list[int], account_id: int, start: date, end: date,
        post_time: time, caption: str, privacy: str = "only_you",
        pre_upload_mode: str = "auto", pre_upload_minutes: int = 10,
        caption_by_media: dict[int, str] | None = None,
    ) -> tuple[int, int]:
        ids = list(dict.fromkeys(media_ids))
        if not ids:
            raise ValueError("Chọn ít nhất một video.")
        if privacy not in {"everyone", "friends", "only_you"}:
            raise ValueError("Chọn một chế độ quyền riêng tư hợp lệ.")
        with self.db.session() as session:
            account = session.get(PublisherAccount, account_id)
            if account is None:
                raise ValueError("Chọn một tài khoản đã kết nối.")
            if account.platform not in {"facebook_page", "tiktok", "instagram", "x", "facebook_personal"}:
                raise ValueError("Kênh này chưa có publisher đã được cấu hình.")
            existing = set(session.exec(select(ScheduledPost.media_id).where(ScheduledPost.account_id == account_id)).all())
            new_ids = [item for item in ids if item not in existing]
            media = session.exec(select(MediaAsset).where(MediaAsset.id.in_(new_ids))).all() if new_ids else []
            if len(media) != len(new_ids):
                raise ValueError("Một số video đã bị xóa khỏi thư viện.")
            days = evenly_spaced_schedule_days(start, end, len(new_ids))
            by_id = {item.id: item for item in media}
            for media_id, day in zip(new_ids, days, strict=True):
                local = datetime.combine(day, post_time, tzinfo=VN)
                if local <= datetime.now(VN) + timedelta(minutes=10):
                    raise ValueError("Thời điểm đầu tiên phải cách hiện tại ít nhất 10 phút.")
                session.add(ScheduledPost(
                    media_id=media_id, account_id=account_id,
                    caption=((caption_by_media or {}).get(media_id) or caption).strip(),
                    privacy=privacy, scheduled_at=local.astimezone(timezone.utc),
                    pre_upload_mode=pre_upload_mode, pre_upload_minutes=pre_upload_minutes,
                ))
            session.commit()
            return len(new_ids), len(ids) - len(new_ids)

    def schedule_suggestions(
        self, suggestions: list[dict], account_id: int, privacy: str = "only_you",
    ) -> tuple[int, int]:
        """Create one post per Muse suggestion, preserving its caption and exact local time."""
        if not suggestions:
            raise ValueError("Muse chưa trả về lịch nào.")
        if privacy not in {"everyone", "friends", "only_you"}:
            raise ValueError("Chọn một chế độ quyền riêng tư hợp lệ.")
        now = datetime.now(timezone.utc) + timedelta(minutes=10)
        with self.db.session() as session:
            account = session.get(PublisherAccount, account_id)
            if account is None:
                raise ValueError("Chọn một tài khoản đã kết nối.")

            seen_ids: set[int] = set()
            to_create: list[tuple[MediaAsset, str, datetime]] = []
            skipped = 0
            for suggestion in suggestions:
                media_id = int(suggestion["media_id"])
                if media_id in seen_ids:
                    skipped += 1
                    continue
                seen_ids.add(media_id)
                existing = session.exec(
                    select(ScheduledPost.id).where(
                        ScheduledPost.media_id == media_id,
                        ScheduledPost.account_id == account_id,
                    )
                ).first()
                if existing is not None:
                    skipped += 1
                    continue
                asset = session.get(MediaAsset, media_id)
                if asset is None:
                    raise ValueError("Một video đã bị xóa khỏi thư viện.")
                scheduled_at = datetime.fromisoformat(str(suggestion["recommended_at"]))
                if scheduled_at.tzinfo is None:
                    raise ValueError("Muse phải trả về giờ có múi thời gian.")
                scheduled_utc = scheduled_at.astimezone(timezone.utc)
                if scheduled_utc <= now:
                    raise ValueError("Muse đã gợi ý một giờ quá gần hoặc đã qua. Hãy tạo gợi ý mới.")
                caption = str(suggestion.get("caption") or "").strip()
                if not caption:
                    raise ValueError("Muse chưa tạo caption cho một video.")
                to_create.append((asset, caption, scheduled_utc))
            for asset, caption, scheduled_utc in to_create:
                session.add(ScheduledPost(
                    media_id=int(asset.id), account_id=account_id,
                    caption=caption, privacy=privacy, scheduled_at=scheduled_utc,
                ))
            session.commit()
            return len(to_create), skipped

    def delete_planned_post(self, post_id: int) -> None:
        with self.db.session() as session:
            post = session.get(ScheduledPost, post_id)
            if post is None:
                return
            if post.status == "uploading":
                raise ValueError("Bài đang tải lên, chờ xong rồi xóa.")
            session.delete(post)
            session.commit()

    def delete_media(self, media_id: int) -> None:
        """Remove an imported video and all its schedules (file on disk kept)."""
        with self.db.session() as session:
            asset = session.get(MediaAsset, media_id)
            if asset is None:
                return
            for post in session.exec(
                select(ScheduledPost).where(ScheduledPost.media_id == media_id)
            ).all():
                if post.status == "uploading":
                    raise ValueError("Video đang được tải lên để đăng, chờ xong rồi xóa.")
                session.delete(post)
            session.delete(asset)
            session.commit()

    @staticmethod
    def estimate_lead_seconds(file_size: int) -> float:
        """Estimate upload lead time from file size at a conservative
        4 Mbps uplink plus 90s for page load/processing/caption."""
        return file_size * 8 / 4_000_000 + 90

    def _post_start_at(self, post: ScheduledPost, asset: MediaAsset | None) -> datetime:
        scheduled = post.scheduled_at
        if scheduled.tzinfo is None:
            scheduled = scheduled.replace(tzinfo=timezone.utc)
        mode = getattr(post, "pre_upload_mode", "auto") or "auto"
        if mode == "at_time":
            return scheduled
        if mode == "pre":
            return scheduled - timedelta(minutes=max(1, int(post.pre_upload_minutes or 10)))
        lead = self.estimate_lead_seconds(asset.file_size if asset else 0)
        return scheduled - timedelta(seconds=lead)

    def disconnect_page(self, account_id: int) -> None:
        self.delete_account(account_id)

    def delete_account(self, account_id: int) -> None:
        """Delete a publishing account, its scheduled posts and Chrome profile."""
        with self.db.session() as session:
            account = session.get(PublisherAccount, account_id)
            if account is None:
                return
            profile_dir = account.profile_dir
            for post in session.exec(
                select(ScheduledPost).where(ScheduledPost.account_id == account_id)
            ).all():
                session.delete(post)
            session.delete(account)
            session.commit()
        if profile_dir:
            target = Path(profile_dir)
            if target.is_dir() and "publisher_profiles" in target.parts:
                shutil.rmtree(target, ignore_errors=True)

    def publish_scheduled(self, post_id: int) -> str:
        with self.db.session() as session:
            post = session.get(ScheduledPost, post_id)
            if post is None:
                raise ValueError("Không tìm thấy bài đăng.")
            if post.status != "planned":
                raise ValueError("Chỉ gửi được bài đang chờ.")
            asset = session.get(MediaAsset, post.media_id)
            account = session.get(PublisherAccount, post.account_id)
            if asset is None or account is None:
                raise ValueError("Video hoặc tài khoản đã bị xóa.")
            post.status = "uploading"
            session.add(post)
            session.commit()
            post_data = (post.scheduled_at, post.caption)
            account_data = (account.platform, account.platform_id, account.access_token_enc)
            path = Path(asset.file_path)
        try:
            platform, page_id, encrypted_token = account_data
            if platform != "facebook_page":
                raise ValueError("Kênh này đăng bằng trình duyệt, dùng publish_scheduled_browser.")
            token = self.crypto.decrypt(encrypted_token) or ""
            def record_remote_id(remote_id: str) -> None:
                with self.db.session() as session:
                    current = session.get(ScheduledPost, post_id)
                    if current:
                        current.status, current.remote_id = "uploading", remote_id
                        session.add(current)
                        session.commit()

            remote_id = FacebookPagePublisher(token).schedule_reel(page_id, path, post_data[1], post_data[0], record_remote_id)
            with self.db.session() as session:
                post = session.get(ScheduledPost, post_id)
                if post:
                    post.status, post.remote_id, post.error = "scheduled", remote_id, None
                    session.add(post)
                    session.commit()
            return remote_id
        except Exception as exc:
            with self.db.session() as session:
                post = session.get(ScheduledPost, post_id)
                if post:
                    post.status, post.error = "failed", str(exc)[:500]
                    session.add(post)
                    session.commit()
            raise

    def due_browser_posts(self) -> list[int]:
        """Planned posts on browser platforms whose time has come."""
        now = datetime.now(timezone.utc)
        with self.db.session() as session:
            posts = session.exec(
                select(ScheduledPost).where(ScheduledPost.status == "planned")
            ).all()
            result = []
            for post in posts:
                account = session.get(PublisherAccount, post.account_id)
                if account is None or account.platform == "facebook_page" or post.id is None:
                    continue
                asset = session.get(MediaAsset, post.media_id)
                if self._post_start_at(post, asset) <= now:
                    result.append(post.id)
            return result

    async def publish_scheduled_browser(self, post_id: int, chrome_executable=None) -> str:
        from engine.browser_publisher import publish_via_browser

        with self.db.session() as session:
            post = session.get(ScheduledPost, post_id)
            if post is None:
                raise ValueError("Không tìm thấy bài đăng.")
            if post.status != "planned":
                raise ValueError("Chỉ gửi được bài đang chờ.")
            asset = session.get(MediaAsset, post.media_id)
            account = session.get(PublisherAccount, post.account_id)
            if asset is None or account is None:
                raise ValueError("Video hoặc tài khoản đã bị xóa.")
            if not account.profile_dir:
                raise ValueError("Tài khoản chưa có hồ sơ Chrome đã đăng nhập.")
            post.status = "uploading"
            session.add(post)
            session.commit()
            platform, profile_dir, caption, privacy, path = (
                account.platform, account.profile_dir, post.caption, post.privacy, Path(asset.file_path),
            )
            publish_at = post.scheduled_at
            if publish_at.tzinfo is None:
                publish_at = publish_at.replace(tzinfo=timezone.utc)
        try:
            remote_id = await publish_via_browser(platform, profile_dir, chrome_executable, path, caption, privacy, publish_at=publish_at)
            with self.db.session() as session:
                post = session.get(ScheduledPost, post_id)
                if post:
                    post.status, post.remote_id, post.error = "published", remote_id, None
                    session.add(post)
                    session.commit()
            return remote_id
        except Exception as exc:
            with self.db.session() as session:
                post = session.get(ScheduledPost, post_id)
                if post:
                    post.status, post.error = "failed", str(exc)[:500]
                    session.add(post)
                    session.commit()
            raise
