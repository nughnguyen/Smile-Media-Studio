from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from core.crypto import CryptoManager


ACTIVATION_ENDPOINT = "https://script.google.com/macros/s/AKfycbxMP-I65C_GbzEd3mgpj40vXhqj6YyzoRRF_rl9RMVWgqiwVn9FlOmHwSDTWzM6TNu3/exec"
LICENSE_PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAwTDSO7CRcgUgnyCv+jB8
q08M3PhpSUjpf92pBcOgjVlokWiJxfR1RQQYyB6vkHd8Zr5o92PxYCanQ7FDFzRP
rp8P9BrkllakOvPy6iZtXUboJvntjwDWwguldN7rm3kkFtLOgc1Qxl6aCMMG1Jbg
uWmS+XDENiIjze/4xPtQdf1tTZxrRGqiZTOILyeHTItGrWALOBvCWP0dol5FevL2
6rX1ku3EQrW7vWNeG6dKPetQ7MQ163yQrC4p1i1Bs5i+YjvgPPupw9PlpOmW7Ptl
H3Y/Es6JX8pUPRxCqMwEJqToJoalPqUXooHy6xL5YRDgZKasR5eW9N6bSMaxQJHP
RQIDAQAB
-----END PUBLIC KEY-----
"""


def _hardware_identity_found() -> bool:
    return _LAST_IDENTITY_FOUND


_LAST_IDENTITY_FOUND = False


def machine_id() -> str:
    """Stable, non-secret device identifier for one-device licenses."""
    material = [platform.system(), platform.machine()]
    identity_found = False
    if sys.platform == "win32":
        # One machine = one fixed ID: BIOS/motherboard UUID first (survives
        # Windows reinstall), MachineGuid as fallback.
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_ComputerSystemProduct).UUID"],
                timeout=8, text=True, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).strip()
            if out and out.strip("{}0-").strip():
                material.append(out)
                identity_found = True
        except Exception:
            pass
        if not identity_found:
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                    value = str(winreg.QueryValueEx(key, "MachineGuid")[0]).strip()
                    if value:
                        material.append(value)
                        identity_found = True
            except OSError:
                pass
    elif sys.platform == "darwin":
        try:
            out = subprocess.check_output(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], timeout=3, text=True, stderr=subprocess.DEVNULL)
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    value = line.split('"')[-2].strip()
                    if value:
                        material.append(value)
                        identity_found = True
                    break
        except Exception:
            pass
    else:
        for path in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
            if path.is_file():
                value = path.read_text(encoding="utf-8").strip()
                if value:
                    material.append(value)
                    identity_found = True
                    break
    # Do not use uuid.getnode(): Windows may pick a different network adapter
    # after a reboot or VPN change, which would invalidate a device license.
    if not identity_found:
        material.append(platform.node())
    global _LAST_IDENTITY_FOUND
    _LAST_IDENTITY_FOUND = identity_found
    digest = hashlib.sha256("|".join(material).encode("utf-8")).hexdigest().upper()
    # Device-XXXX-XXXX-XXXX-XXXX-XXXX, deterministic from hardware identity:
    # same machine always yields the same code, different machines differ.
    return "Device-" + "-".join(digest[i:i + 4] for i in range(0, 20, 4))


class LicenseClient:
    def __init__(self, crypto: CryptoManager, cache_path: str | Path, device_id: str | None = None) -> None:
        self.crypto = crypto
        self.cache_path = Path(cache_path)
        self._public_key = serialization.load_pem_public_key(LICENSE_PUBLIC_KEY)
        self.device_id = device_id or self._load_or_create_device_id()

    @staticmethod
    def _valid_device_id(value: Any) -> bool:
        text = str(value or "")
        if text.startswith("Device-"):
            parts = text[7:].split("-")
            return len(parts) == 5 and all(len(x) == 4 and all(c in "0123456789ABCDEF" for c in x) for x in parts)
        return len(text) == 64 and all(char in "0123456789abcdef" for char in text.lower())

    def _cached_signed_device_id(self) -> str | None:
        if not self.cache_path.is_file():
            return None
        try:
            local = json.loads(self.crypto.decrypt(self.cache_path.read_text(encoding="utf-8")) or "{}")
            payload = self._verify({"payload": local.get("payload"), "signature": local.get("signature")})
            value = str(payload.get("machineId") or "")
            return value if self._valid_device_id(value) else None
        except Exception:
            return None

    def _load_or_create_device_id(self) -> str:
        path = self.cache_path.with_name("smile_device_id")
        # Preserve the ID from an existing signed license so this fix does not
        # force customers to buy or activate another key after updating.
        hardware_id = machine_id()
        cached_id = self._cached_signed_device_id()
        if cached_id:
            # Already licensed on this machine: keep that ID so an update
            # never forces re-activation. New installs get the fixed
            # hardware ID below (one machine = one ID, forever).
            device_id = cached_id
        else:
            device_id = hardware_id
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(device_id, encoding="ascii")
        except OSError:
            pass
        return device_id

    def cached(self) -> dict[str, Any] | None:
        if not self.cache_path.is_file():
            return None
        try:
            encrypted = self.cache_path.read_text(encoding="utf-8")
            envelope = json.loads(self.crypto.decrypt(encrypted) or "{}")
            return self._verify(envelope)
        except Exception:
            return None

    def has_access(self) -> bool:
        payload = self.cached()
        if not payload or payload.get("machineId") != self.device_id or payload.get("status") != "active":
            return False
        expires = payload.get("validUntil")
        if not expires:
            return str(payload.get("plan", "")).upper() in {"LIFETIME", "FOREVER"}
        try:
            return datetime.fromisoformat(str(expires).replace("Z", "+00:00")) > datetime.now(timezone.utc)
        except ValueError:
            return False

    def revalidate(self) -> bool:
        if not self.has_access():
            return False
        try:
            self.check()
            return self.has_access()
        except ConnectionError:
            # The cached RSA-signed license remains usable until its signed expiry while offline.
            return self.has_access()
        except Exception:
            self.cache_path.unlink(missing_ok=True)
            return False

    def start_trial(self) -> dict[str, Any]:
        return self._request({"action": "startTrial", "machineId": self.device_id})

    def activate(self, key: str, full_name: str, phone: str) -> dict[str, Any]:
        return self._request({"action": "activate", "machineId": self.device_id, "key": key.strip(), "fullName": full_name.strip(), "phone": phone.strip()})

    def check(self) -> dict[str, Any]:
        payload = self.cached()
        if not payload:
            raise ValueError("Chưa có giấy phép đã lưu trên thiết bị này.")
        raw = json.loads(self.crypto.decrypt(self.cache_path.read_text(encoding="utf-8")) or "{}")
        return self._request({"action": "check", "machineId": self.device_id, "key": raw.get("licenseKey", ""), "trial": bool(raw.get("trial"))})

    def _request(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = httpx.post(ACTIVATION_ENDPOINT, json=body, timeout=20.0, follow_redirects=True)
            response.raise_for_status()
            envelope = response.json()
            if envelope.get("ok") is False:
                raise ValueError(str(envelope.get("error") or "Máy chủ không chấp nhận yêu cầu."))
            payload = self._verify(envelope)
            if payload.get("machineId") != self.device_id or payload.get("status") != "active":
                raise ValueError("Giấy phép không dành cho thiết bị này hoặc đã bị thu hồi.")
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            local = {**envelope, "licenseKey": body.get("key", ""), "trial": body.get("action") == "startTrial" or bool(body.get("trial"))}
            self.cache_path.write_text(self.crypto.encrypt(json.dumps(local, separators=(",", ":"))) or "", encoding="utf-8")
            return payload
        except httpx.HTTPError as exc:
            raise ConnectionError("Không kết nối được máy chủ cấp phép. Kiểm tra mạng rồi thử lại.") from exc

    def _verify(self, envelope: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(envelope, dict) or not isinstance(envelope.get("payload"), str) or not isinstance(envelope.get("signature"), str):
            raise ValueError("Phản hồi cấp phép không hợp lệ.")
        raw = envelope["payload"].encode("utf-8")
        signature = base64.b64decode(envelope["signature"], validate=True)
        self._public_key.verify(signature, raw, padding.PKCS1v15(), hashes.SHA256())
        payload = json.loads(raw.decode("utf-8"))
        if int(payload.get("schemaVersion", 0)) != 1:
            raise ValueError("Phiên bản giấy phép không được hỗ trợ.")
        return payload
