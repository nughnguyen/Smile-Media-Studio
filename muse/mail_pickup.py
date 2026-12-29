from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from urllib.parse import quote, urlparse

from curl_cffi.requests import AsyncSession

logger = logging.getLogger("smile_media_studio.mail_pickup")

DEFAULT_MAIL_PICKUP_URL = "https://mail.412559.xyz"

# Verified against live Meta/Muse inbox messages on mail.412559.xyz:
# Subject: "Use code 217094 to log in"
# Body:    "Login code 217094" | "Confirmation code 677587"
_OTP_PATTERNS = (
    re.compile(r"Use code\s+(\d{5,8})\s+to log in", re.IGNORECASE),
    re.compile(r"Login code\s*[:\-]?\s*(\d{5,8})", re.IGNORECASE),
    re.compile(r"Confirmation code\s*[:\-]?\s*(\d{5,8})", re.IGNORECASE),
    re.compile(r"verification code\s*(?:is)?\s*[:\-]?\s*(\d{5,8})", re.IGNORECASE),
    re.compile(r"验证码\s*[为是:\-]?\s*(\d{5,8})"),
    re.compile(r"\b(\d{6})\b"),
)


@dataclass
class PickupMailMessage:
    id: str
    sender: str
    subject: str
    received_at: datetime | None
    raw_received_at: str
    text: str
    otp_code: str | None = None


def extract_otp_from_text(subject: str, body: str) -> str | None:
    """Extract 5-8 digit OTP verification code from email subject and plain-text body."""
    combined = f"{subject}\n{body}"
    for pat in _OTP_PATTERNS:
        m = pat.search(combined)
        if m:
            return m.group(1)
    return None


def _parse_iso_dt(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def parse_direct_pickup_endpoint(pickup_url: str, fallback_email: str = "") -> str:
    """
    Convert a storefront pickup page URL like `https://xingxuanai.shop/a/user@domain.live`
    into its direct JSON API endpoint `https://xingxuanai.shop/api/v1/code/<token>?format=json`.
    """
    u = pickup_url.strip()
    if "/api/v1/code/" in u:
        return u if "format=json" in u else (f"{u}&format=json" if "?" in u else f"{u}?format=json")
    parsed = urlparse(u)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path or ""
    m = re.match(r"^/a/(.+)$", path)
    token = m.group(1).strip() if m else (fallback_email.strip() or path.strip("/"))
    return f"{origin}/api/v1/code/{quote(token, safe='')}?format=json"


class MailPickupClient:
    """
    Async client for the card-shop mailbox pickup station (`https://mail.412559.xyz`).
    Logs in with the `email----password` credentials and extracts Meta/Muse 6-digit OTP codes.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_MAIL_PICKUP_URL,
        timeout_sec: float = 15.0,
        *,
        cache_file: Path | None = None,
        crypto: Any | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self._cache_file = cache_file
        self._crypto = crypto
        self._cookie_cache: dict[str, dict[str, str]] = {}
        self._token_cache: dict[str, str] = {}
        self._login_lock = asyncio.Lock()
        self._load_disk_cache()

    def _load_disk_cache(self) -> None:
        if self._cache_file is None or not self._cache_file.is_file():
            return
        try:
            raw = self._cache_file.read_text(encoding="utf-8").strip()
            if not raw:
                return
            data = self._crypto.decrypt_json(raw) if self._crypto is not None else json.loads(raw)
            if isinstance(data, dict):
                cookies = data.get("cookies")
                tokens = data.get("tokens")
                if isinstance(cookies, dict):
                    self._cookie_cache.update(
                        {str(k): {str(ck): str(cv) for ck, cv in v.items()} for k, v in cookies.items() if isinstance(v, dict)}
                    )
                if isinstance(tokens, dict):
                    self._token_cache.update({str(k): str(v) for k, v in tokens.items() if v})
        except Exception:
            pass

    def _save_disk_cache(self) -> None:
        if self._cache_file is None:
            return
        try:
            self._cache_file.parent.mkdir(parents=True, exist_ok=True)
            payload = {"cookies": self._cookie_cache, "tokens": self._token_cache}
            text = (
                self._crypto.encrypt_json(payload)
                if self._crypto is not None
                else json.dumps(payload, ensure_ascii=False)
            )
            self._cache_file.write_text(text, encoding="utf-8")
        except Exception:
            pass

    def _headers(self) -> dict[str, str]:
        # Mandatory Origin & Referer required by mail.412559.xyz CSRF/Origin check
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": self.base_url,
            "Referer": f"{self.base_url}/",
        }

    async def _authenticate_mailbox(
        self,
        email: str,
        password: str,
        *,
        proxy_url: str | None = None,
    ) -> tuple[dict[str, str], str | None]:
        key = f"{self.base_url}|{email.strip().lower()}"
        hdrs = self._headers()
        async with self._login_lock:
            # Re-check cache inside lock in case a concurrent call just logged in
            if key in self._cookie_cache or key in self._token_cache:
                return dict(self._cookie_cache.get(key, {})), self._token_cache.get(key)

            backoffs = (2.5, 5.0, 10.0, 16.0)
            async with AsyncSession(
                impersonate="chrome",
                proxy=proxy_url,
                headers=hdrs,
                timeout=self.timeout_sec,
            ) as session:
                login_resp = await session.post(
                    f"{self.base_url}/api/login",
                    json={"email": email.strip(), "password": password},
                )
                for wait_s in backoffs:
                    if login_resp.status_code != 429:
                        break
                    await asyncio.sleep(wait_s)
                    login_resp = await session.post(
                        f"{self.base_url}/api/login",
                        json={"email": email.strip(), "password": password},
                    )

                if login_resp.status_code != 200:
                    detail = self._extract_detail(login_resp)
                    raise RuntimeError(
                        f"Mailbox login failed ({login_resp.status_code}) for {email}: {detail}"
                    )

                cookies = {str(k): str(v) for k, v in session.cookies.items()}
                token: str | None = None
                try:
                    body = login_resp.json()
                    if isinstance(body, dict):
                        tok = body.get("access_token") or body.get("token")
                        if tok:
                            token = str(tok)
                except Exception:
                    pass

                self._cookie_cache[key] = cookies
                if token:
                    self._token_cache[key] = token
                self._save_disk_cache()
                return dict(cookies), token

    async def fetch_from_direct_url(
        self,
        pickup_url: str,
        email: str = "",
        *,
        proxy_url: str | None = None,
    ) -> list[PickupMailMessage]:
        """
        Query passwordless direct OTP pickup URL (`https://xingxuanai.shop/a/<email>`
        -> `/api/v1/code/<token>?format=json`).
        """
        api_url = parse_direct_pickup_endpoint(pickup_url, fallback_email=email)
        parsed_u = urlparse(api_url)
        origin = f"{parsed_u.scheme}://{parsed_u.netloc}"
        hdrs = {
            "Accept": "application/json",
            "Referer": pickup_url,
            "Origin": origin,
        }
        async with AsyncSession(
            impersonate="chrome",
            proxy=proxy_url,
            headers=hdrs,
            timeout=self.timeout_sec,
        ) as session:
            resp = await session.get(api_url)
            if resp.status_code in (429, 502, 503, 504):
                await asyncio.sleep(0.5)
                resp = await session.get(api_url)
            if resp.status_code != 200 and resp.status_code != 503:
                raise RuntimeError(f"Direct OTP URL HTTP {resp.status_code} for {email or pickup_url}")
            payload = resp.json()
            d = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(d, dict):
                return []
            st = str(d.get("status") or "").lower()
            if st == "invalid":
                reason = str(d.get("reason") or d.get("message") or "invalid")
                raise RuntimeError(f"OTP pickup link invalid for {email}: {reason}")
            code = str(d.get("code") or "").strip()
            if st != "ok" or not code:
                return []
            raw_dt = str(d.get("received_at") or d.get("sent_at") or d.get("checked_at") or "")
            msg_id = f"{code}|{d.get('sent_at') or ''}|{d.get('received_at') or ''}"
            return [
                PickupMailMessage(
                    id=msg_id,
                    sender="noreply@muse.ai",
                    subject=f"Muse Login Code {code}",
                    received_at=_parse_iso_dt(raw_dt),
                    raw_received_at=raw_dt,
                    text=str(d.get("message") or f"Login code {code}"),
                    otp_code=code,
                )
            ]

    async def fetch_messages(
        self,
        email: str,
        password: str = "",
        *,
        proxy_url: str | None = None,
        otp_pickup_url: str | None = None,
    ) -> list[PickupMailMessage]:
        """
        Fetch inbox messages from either a direct passwordless OTP pickup URL (`xingxuanai.shop/a/...`)
        or `/api/messages` on `mail.412559.xyz`.
        """
        if otp_pickup_url and otp_pickup_url.strip():
            return await self.fetch_from_direct_url(otp_pickup_url.strip(), email=email, proxy_url=proxy_url)
        key = f"{self.base_url}|{email.strip().lower()}"
        cookies = dict(self._cookie_cache.get(key, {}))
        token = self._token_cache.get(key)
        if not cookies and not token:
            cookies, token = await self._authenticate_mailbox(email, password, proxy_url=proxy_url)

        hdrs = self._headers()
        if token:
            hdrs["Authorization"] = f"Bearer {token}"

        async with AsyncSession(
            impersonate="chrome",
            proxy=proxy_url,
            headers=hdrs,
            cookies=cookies or None,
            timeout=self.timeout_sec,
        ) as session:
            msg_resp = await session.get(f"{self.base_url}/api/messages")
            if msg_resp.status_code in (401, 403):
                # Session expired -> clear cache and re-authenticate once
                self._cookie_cache.pop(key, None)
                self._token_cache.pop(key, None)
                cookies, token = await self._authenticate_mailbox(email, password, proxy_url=proxy_url)
                if token:
                    hdrs["Authorization"] = f"Bearer {token}"
                msg_resp = await session.get(
                    f"{self.base_url}/api/messages",
                    headers=hdrs,
                    cookies=cookies or None,
                )

            if msg_resp.status_code != 200:
                detail = self._extract_detail(msg_resp)
                raise RuntimeError(
                    f"Mailbox fetch failed ({msg_resp.status_code}) for {email}: {detail}"
                )

            data = msg_resp.json()
            raw_list = data.get("messages") if isinstance(data, dict) else []
            if not isinstance(raw_list, list):
                return []

            parsed: list[PickupMailMessage] = []
            for item in raw_list:
                if not isinstance(item, dict):
                    continue
                subj = str(item.get("subject") or "")
                body = str(item.get("text") or "")
                raw_dt = str(item.get("received_at") or "")
                parsed.append(
                    PickupMailMessage(
                        id=str(item.get("id") or ""),
                        sender=str(item.get("from") or ""),
                        subject=subj,
                        received_at=_parse_iso_dt(raw_dt),
                        raw_received_at=raw_dt,
                        text=body,
                        otp_code=extract_otp_from_text(subj, body),
                    )
                )
            return parsed

    async def verify_credentials(
        self,
        email: str,
        password: str,
        *,
        proxy_url: str | None = None,
    ) -> tuple[bool, int, str | None]:
        """
        Verify mailbox credentials and return `(ok, message_count, latest_otp)`.
        """
        msgs = await self.fetch_messages(email, password, proxy_url=proxy_url)
        latest_otp = next((m.otp_code for m in msgs if m.otp_code), None)
        return True, len(msgs), latest_otp

    async def peek_latest_otp(
        self,
        email: str,
        password: str = "",
        *,
        proxy_url: str | None = None,
        otp_pickup_url: str | None = None,
    ) -> PickupMailMessage | None:
        """Return the most recent inbox message containing an OTP code (if any)."""
        msgs = await self.fetch_messages(
            email,
            password,
            proxy_url=proxy_url,
            otp_pickup_url=otp_pickup_url,
        )
        for m in msgs:
            if m.otp_code:
                return m
        return None

    async def snapshot_message_ids(
        self,
        email: str,
        password: str,
        *,
        proxy_url: str | None = None,
    ) -> set[str]:
        """Record existing message IDs right before triggering a new OTP request on Muse."""
        msgs = await self.fetch_messages(email, password, proxy_url=proxy_url)
        return {m.id for m in msgs if m.id}

    async def poll_for_new_otp(
        self,
        email: str,
        password: str,
        *,
        known_ids: set[str] | None = None,
        min_received_at: datetime | None = None,
        timeout_sec: float = 90.0,
        poll_interval_sec: float = 4.0,
        proxy_url: str | None = None,
    ) -> PickupMailMessage:
        """
        Poll `mail.412559.xyz` until a brand-new OTP email arrives (filtered by `known_ids`
        and/or `min_received_at` UTC timestamp).
        """
        seen = known_ids or set()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_sec
        while loop.time() < deadline:
            try:
                msgs = await self.fetch_messages(email, password, proxy_url=proxy_url)
                for m in msgs:
                    if not m.otp_code or m.id in seen:
                        continue
                    if min_received_at is not None and m.received_at is not None:
                        if m.received_at < min_received_at:
                            continue
                    logger.info(
                        "Captured new OTP code %s for %s (msg_id=%s, from=%s)",
                        m.otp_code,
                        email,
                        m.id,
                        m.sender,
                    )
                    return m
            except Exception as exc:
                logger.warning("Transient mailbox poll warning for %s: %s", email, exc)
            await asyncio.sleep(poll_interval_sec)

        raise TimeoutError(f"Timed out after {int(timeout_sec)}s waiting for new OTP email for {email}")

    @staticmethod
    def _extract_detail(resp: Any) -> str:
        try:
            d = resp.json()
            if isinstance(d, dict) and d.get("detail"):
                return str(d["detail"])
        except Exception:
            pass
        return (getattr(resp, "text", "") or "")[:160]
