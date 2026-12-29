from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx

APP_VERSION = "2.3.0"


def _version_tuple(raw: str) -> tuple[int, ...]:
    clean = raw.strip().lower().removeprefix("v").split("+", 1)[0].split("-", 1)[0]
    values = []
    for item in clean.split("."):
        digits = "".join(char for char in item if char.isdigit())
        values.append(int(digits or 0))
    return tuple(values or [0])


class ReleaseUpdater:
    def __init__(self, settings_path: str | Path) -> None:
        self.settings_path = Path(settings_path)

    def repository(self) -> str:
        env = os.environ.get("SMILE_MEDIA_RELEASE_REPOSITORY", "").strip()
        if env:
            return env
        try:
            saved = str(json.loads(self.settings_path.read_text(encoding="utf-8")).get("repository", "")).strip()
        except Exception:
            saved = ""
        return saved or "nughnguyen/Smile-Media-Studio"

    def _settings(self) -> dict:
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_settings(self, data: dict) -> None:
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        self.settings_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def skipped_version(self) -> str:
        return str(self._settings().get("skipped_version", "")).strip()

    def skip_version(self, version: str) -> None:
        data = self._settings()
        data["skipped_version"] = version
        data.pop("remind_after", None)
        self._save_settings(data)

    def remind_after(self) -> float:
        try:
            return float(self._settings().get("remind_after", 0) or 0)
        except Exception:
            return 0.0

    def remind_later(self, hours: float = 24.0) -> None:
        import time

        data = self._settings()
        data["remind_after"] = time.time() + hours * 3600
        self._save_settings(data)

    def save_repository(self, repository: str) -> str:
        normalized = repository.strip().removeprefix("https://github.com/").strip("/")
        if not normalized or len(normalized.split("/")) != 2 or any(part in ("", ".", "..") for part in normalized.split("/")):
            raise ValueError("Nhập repo GitHub dạng owner/repository.")
        data = self._settings()
        data["repository"] = normalized
        self._save_settings(data)
        return normalized

    def check(self) -> dict[str, Any]:
        repository = self.repository()
        if not repository:
            raise ValueError("Chưa cấu hình repo GitHub phát hành Smile Media Studio.")
        response = httpx.get(f"https://api.github.com/repos/{repository}/releases/latest", headers={"Accept": "application/vnd.github+json"}, timeout=20.0, follow_redirects=True)
        response.raise_for_status()
        release = response.json()
        latest = str(release.get("tag_name", ""))
        if not latest:
            raise ValueError("Release mới nhất không có tag phiên bản.")
        release["is_update"] = _version_tuple(latest) > _version_tuple(APP_VERSION)
        release["current_version"] = APP_VERSION
        return release

    def download(self, release: dict[str, Any]) -> Path:
        assets = release.get("assets") or []
        if sys.platform == "win32":
            expected = "SmileMediaStudio-Windows-x64-Setup.exe"
        elif sys.platform == "darwin":
            expected = "SmileMediaStudio-macOS-"
        else:
            raise RuntimeError("Tự cập nhật hiện chỉ hỗ trợ Windows và macOS.")
        asset = next((item for item in assets if str(item.get("name", "")).startswith(expected)), None)
        if not asset:
            raise FileNotFoundError(f"Release {release.get('tag_name')} chưa đính kèm gói Smile Media Studio phù hợp.")
        url = str(asset.get("browser_download_url", ""))
        if not url.startswith("https://github.com/"):
            raise ValueError("Đường dẫn gói cập nhật không hợp lệ.")
        suffix = Path(str(asset["name"])).suffix or ".download"
        destination = Path(tempfile.gettempdir()) / f"SmileMediaStudio-update-{release.get('tag_name')}{suffix}"
        digest = asset.get("digest")
        hasher = hashlib.sha256()
        with httpx.stream("GET", url, timeout=120.0, follow_redirects=True) as response:
            response.raise_for_status()
            with destination.open("wb") as output:
                for chunk in response.iter_bytes(1024 * 1024):
                    output.write(chunk); hasher.update(chunk)
        if digest and str(digest).lower() != "sha256:" + hasher.hexdigest():
            destination.unlink(missing_ok=True)
            raise ValueError("SHA-256 gói cập nhật không khớp với GitHub Release.")
        return destination

    @staticmethod
    def launch_installer(path: Path) -> None:
        if sys.platform == "win32" and path.suffix.lower() == ".exe":
            subprocess.Popen([str(path), "/VERYSILENT", "/NORESTART"], close_fds=True)
        elif sys.platform == "darwin" and path.suffix.lower() == ".dmg":
            subprocess.Popen(["open", str(path)], close_fds=True)
        else:
            raise RuntimeError("Loại gói cập nhật không hỗ trợ.")
