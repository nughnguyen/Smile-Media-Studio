from __future__ import annotations

import asyncio
import logging
import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from curl_cffi.requests import AsyncSession

from core.config import StudioConfig
from core.crypto import CryptoManager
from core.database import Account, Database, utc_now
from core.vpn_manager import VpnManager
from muse.errors import (
    MuseAuthError,
    MuseCaptchaError,
    MuseError,
    classify_muse_response,
    classify_transport_exception,
)
from muse.mail_pickup import MailPickupClient, PickupMailMessage

logger = logging.getLogger("smile_media_studio.auth")

CaptchaChallengeHook = Callable[[dict[str, Any]], Awaitable[str | None]]


@dataclass
class SessionCredentials:
    cookies: dict[str, str]
    refresh_token: str | None = None
    access_token: str | None = None
    cookies_exp: dict[str, int] | None = None


ONE_TAP_COOKIE = "__Host-hatch_one_tap"
DEVICE_COOKIE = "hatch_native_auth_device"
SESS_RENEW_THRESHOLD_SEC = 15 * 86400
ONETAP_RENEW_THRESHOLD_SEC = 30 * 86400
EPHEMERAL_AUTH_COOKIES = frozenset({
    "hatch_native_auth_csrf",
    "hatch_native_auth_state",
    "hatch_native_auth_temp",
    "hatch_native_auth_save_login",
    "hatch_native_auth_provider_sso",
    "hatch_native_auth_provider_disclosure",
    "hatch_native_auth_provider_completion",
    "oauth_csrf_token",
    "hatch_post_login_oauth_url",
})


class MuseAuthManager:
    """
    Multi-mode authentication manager for Muse accounts:
      1. API Auto-Login via curl_cffi (Chrome TLS + socks5h SG + optional challenge hook)
      2. Patchright Auto-Login with isolated per-account profile & human timing jitter
      3. Manual Assist (headed SG-isolated browser for one-time OAuth/verification capture)
      + Silent refresh_session()
    """

    AUTH_COOKIE_KEYS = (
        "hatch_sess",
        "__Host-hatch_one_tap",
        "hatch_gw",
        "hatch_vml",
        "abra_sess",
        "ecto_1_sess",
        "c_user",
        "xs",
        "muse_session",
        "access_token",
        "session_token",
        "__Secure-next-auth.session-token",
    )

    def __init__(
        self,
        config: StudioConfig,
        db: Database,
        crypto: CryptoManager,
        vpn: VpnManager,
        captcha_hook: CaptchaChallengeHook | None = None,
        mail_pickup: MailPickupClient | None = None,
    ) -> None:
        self.config = config
        self.db = db
        self.crypto = crypto
        self.vpn = vpn
        self.captcha_hook = captcha_hook
        self.mail_pickup = mail_pickup or MailPickupClient(
            base_url=self.config.muse.mail_pickup_url,
            cache_file=self.config.storage_path / ".mail_sessions.enc",
            crypto=self.crypto,
        )
        self._profile_locks: dict[int, asyncio.Lock] = {}

    def get_profile_lock(self, account_id: int | None) -> asyncio.Lock:
        """Serialize Chromium persistent-profile launches per account to avoid SingletonLock collisions."""
        key = int(account_id or 0)
        lock = self._profile_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._profile_locks[key] = lock
        return lock

    def _get_pickup_client(self) -> MailPickupClient:
        self.mail_pickup.base_url = self.config.muse.mail_pickup_url.rstrip("/")
        return self.mail_pickup

    async def peek_account_otp(self, account: Account) -> PickupMailMessage | None:
        """
        Fetch the most recent Meta/Muse OTP code from either the account's direct passwordless
        OTP pickup URL (`xingxuanai.shop/a/...`) or `mail.412559.xyz`.
        """
        otp_url = getattr(account, "otp_pickup_url", None)
        password = self.crypto.decrypt(account.password_enc) if account.password_enc else ""
        if not password and not otp_url:
            raise MuseAuthError(f"Tài khoản {account.email} chưa lưu mật khẩu hòm thư hoặc link lấy OTP")
        return await self._get_pickup_client().peek_latest_otp(
            account.email,
            password,
            otp_pickup_url=otp_url,
        )

    async def check_account_mailbox(self, account: Account) -> tuple[bool, int, str | None]:
        """Verify mailbox login on `mail.412559.xyz` and return `(ok, msg_count, latest_otp)`."""
        password = self.crypto.decrypt(account.password_enc) if account.password_enc else ""
        if not password:
            raise MuseAuthError(f"Tài khoản {account.email} chưa lưu mật khẩu hòm thư")
        return await self._get_pickup_client().verify_credentials(account.email, password)

    def ensure_account_profile_dir(self, account: Account) -> Path:
        acc_id = account.id or 0
        default_rel = f"storage/profiles/acc_{acc_id}"
        if account.profile_dir:
            raw_p = Path(account.profile_dir)
            if not raw_p.is_absolute():
                p = self.config.resolve_path(account.profile_dir)
            elif raw_p.exists():
                p = raw_p
            else:
                p = self.config.profiles_dir / f"acc_{acc_id}"
        else:
            p = self.config.profiles_dir / f"acc_{acc_id}"
        p.mkdir(parents=True, exist_ok=True)
        if not account.profile_dir and account.id is not None:
            with self.db.session() as sess:
                db_acc = sess.get(Account, account.id)
                if db_acc is not None:
                    db_acc.profile_dir = default_rel
                    sess.add(db_acc)
                    sess.commit()
                    account.profile_dir = default_rel
        return p

    def load_session_cookies(self, account: Account) -> dict[str, str]:
        if not account.cookies_enc:
            return {}
        raw = self.crypto.decrypt_json(account.cookies_enc)
        if isinstance(raw, dict):
            return {
                str(k): str(v)
                for k, v in raw.items()
                if k and v and str(k) not in EPHEMERAL_AUTH_COOKIES
            }
        if isinstance(raw, list):
            result: dict[str, str] = {}
            for item in raw:
                if isinstance(item, dict) and item.get("name") and item.get("value") is not None:
                    name = str(item["name"])
                    if name not in EPHEMERAL_AUTH_COOKIES:
                        result[name] = str(item["value"])
            return result
        return {}

    @staticmethod
    def load_cookies_exp(account: Account) -> dict[str, int]:
        if not getattr(account, "cookies_exp_json", None):
            return {}
        try:
            import json

            parsed = json.loads(account.cookies_exp_json)
            if isinstance(parsed, dict):
                return {
                    str(k): int(v)
                    for k, v in parsed.items()
                    if isinstance(v, (int, float)) and int(v) > 0 and str(k) not in EPHEMERAL_AUTH_COOKIES
                }
        except Exception:
            pass
        return {}

    @staticmethod
    def needs_one_tap_renewal(
        cookies: dict[str, str],
        cookies_exp: dict[str, int] | None = None,
        now_ts: int | None = None,
    ) -> bool:
        """Ported from czg86389-hub/muse2api: check if __Host-hatch_one_tap should proactively renew hatch_sess."""
        import time

        if not cookies.get(ONE_TAP_COOKIE):
            return False
        ce = cookies_exp or {}
        cur = int(time.time() if now_ts is None else now_ts)
        ot_exp = ce.get(ONE_TAP_COOKIE, 0)
        if ot_exp > 0 and ot_exp <= cur:
            return False
        if not cookies.get("hatch_sess"):
            return True
        sess_exp = ce.get("hatch_sess", 0)
        if sess_exp > 0 and (sess_exp - cur) < SESS_RENEW_THRESHOLD_SEC:
            return True
        dev_exp = ce.get(DEVICE_COOKIE, 0)
        if cookies.get(DEVICE_COOKIE) and dev_exp > 0 and (dev_exp - cur) < SESS_RENEW_THRESHOLD_SEC:
            return True
        if ot_exp > 0 and (ot_exp - cur) < ONETAP_RENEW_THRESHOLD_SEC:
            return True
        return False

    def persist_credentials(self, account: Account, creds: SessionCredentials) -> Account:
        import json

        if account.id is None:
            raise ValueError("Account must be persisted in DB before saving credentials")
        cookies_payload = {
            str(k): str(v)
            for k, v in creds.cookies.items()
            if k and v and str(k) not in EPHEMERAL_AUTH_COOKIES
        }
        if creds.access_token and "access_token" not in cookies_payload:
            cookies_payload["access_token"] = creds.access_token

        with self.db.session() as sess:
            db_acc = sess.get(Account, account.id)
            if db_acc is None:
                raise ValueError(f"Account id={account.id} no longer exists")
            db_acc.cookies_enc = self.crypto.encrypt_json(cookies_payload)
            if creds.cookies_exp is not None:
                merged_exp = self.load_cookies_exp(db_acc)
                for ek, ev in creds.cookies_exp.items():
                    if ev > 0 and ek not in EPHEMERAL_AUTH_COOKIES:
                        merged_exp[str(ek)] = int(ev)
                db_acc.cookies_exp_json = json.dumps(merged_exp)
            if creds.refresh_token is not None:
                db_acc.refresh_token_enc = self.crypto.encrypt(creds.refresh_token)
            if db_acc.status in ("need_relogin", "quarantined", "cooldown"):
                db_acc.status = "ready"
            db_acc.fail_count = 0
            db_acc.last_used_at = utc_now()
            sess.add(db_acc)
            sess.commit()
            sess.refresh(db_acc)
            return db_acc

    @staticmethod
    def _harvest_muse_cookie_jar(
        session: AsyncSession,
        jar: dict[str, str],
        exp_jar: dict[str, int] | None = None,
    ) -> None:
        """Harvest muse.ai cookies directly from curl_cffi's underlying jar without cross-domain CookieConflict."""
        for c in session.cookies.jar:
            dom = (getattr(c, "domain", "") or "").lower()
            if not dom or "muse.ai" in dom:
                if c.value:
                    jar[str(c.name)] = str(c.value)
                    if exp_jar is not None and getattr(c, "expires", None):
                        try:
                            exp_val = int(float(c.expires))
                            if exp_val > 0:
                                exp_jar[str(c.name)] = exp_val
                        except Exception:
                            pass

    # ------------------------------------------------------------------
    # Mode 1.5: Pure-HTTP Native OTP Login (`/api/auth/native/*` + One-Tap Minting)
    # ------------------------------------------------------------------
    async def login_native_http_otp(
        self,
        account: Account,
        *,
        on_otp_code: Callable[[str], Any] | None = None,
        otp_timeout_sec: float = 65.0,
    ) -> SessionCredentials:
        """
        Zero-browser pure-HTTP native Muse OTP login over Singapore SOCKS5h (`curl_cffi` Chrome TLS):
          1. `GET /` -> `POST /api/auth/native/restart` -> `POST /api/auth/native/send-otp`
          2. Polls `account.otp_pickup_url` (`xingxuanai.shop`) or `mail.412559.xyz` for the 6-digit OTP
          3. `POST /api/auth/native/confirm-otp` (`remember_device=True`) -> mints `hatch_sess` (+30d),
             `__Host-hatch_one_tap` (+90d), and `hatch_native_auth_device` (+30d)
          4. `GET /api/session?vm_state=live` + best-effort `POST /api/hatch/vm/wake` (+48h `hatch_vml`)
        """
        import json
        import time

        await self.vpn.ensure_safe_exit(account=account, force_real=not self.config.use_mock_muse)
        password = self.crypto.decrypt(account.password_enc) if account.password_enc else ""
        otp_url = getattr(account, "otp_pickup_url", None)
        if not password and not otp_url:
            raise MuseAuthError(f"Tài khoản {account.email} chưa có mật khẩu hòm thư hoặc link lấy OTP")

        if self.config.use_mock_muse:
            await asyncio.sleep(self.config.muse.mock_delay_sec)
            creds = self._make_mock_creds(account.email)
            self.persist_credentials(account, creds)
            return creds

        proxy_url = self.vpn.resolve_account_proxy_url(account)
        base_url = self.config.muse.base_url.rstrip("/")
        pickup = self._get_pickup_client()

        known_ids: set[str] = set()
        try:
            pre_msgs = await pickup.fetch_messages(
                account.email,
                password,
                otp_pickup_url=otp_url,
            )
            known_ids = {m.id for m in pre_msgs if m.id}
        except Exception:
            pass

        otp_triggered_at = datetime.now(timezone.utc) - timedelta(seconds=20)
        jar: dict[str, str] = {}
        exp_jar: dict[str, int] = {}
        base_hdrs = {
            "Accept": "*/*",
            "Content-Type": "application/json",
            "Origin": base_url,
            "Referer": f"{base_url}/",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
        }

        async with AsyncSession(impersonate="chrome", proxy=proxy_url, timeout=30) as s:
            await s.get(f"{base_url}/", headers={"Accept": "text/html,application/xhtml+xml"}, allow_redirects=True)
            self._harvest_muse_cookie_jar(s, jar, exp_jar)

            async def _post_native(ep: str, payload: dict[str, Any], csrf: str | None = None) -> Any:
                hdrs = dict(base_hdrs)
                if csrf:
                    hdrs["X-Hatch-CSRF-Token"] = csrf
                if jar:
                    hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items() if v)
                resp = await s.post(
                    f"{base_url}/api/auth/native/{ep}",
                    headers=hdrs,
                    data=json.dumps(payload),
                    allow_redirects=False,
                )
                self._harvest_muse_cookie_jar(s, jar, exp_jar)
                return resp

            r_rst = await _post_native("restart", {"resume": False})
            if r_rst.status_code not in (200, 201):
                raise MuseAuthError(
                    f"Native /restart HTTP {r_rst.status_code} cho {account.email}",
                    status_code=r_rst.status_code,
                )
            j_rst = self._safe_json(r_rst)
            csrf = j_rst.get("csrf_token") if isinstance(j_rst, dict) else None
            if not isinstance(csrf, str) or not csrf:
                raise MuseAuthError(f"Native /restart không trả csrf_token cho {account.email}")

            r_send = await _post_native("send-otp", {"contact_point": account.email.strip()}, csrf=csrf)
            j_send = self._safe_json(r_send)
            if r_send.status_code not in (200, 201):
                err_type = j_send.get("type") if isinstance(j_send, dict) else ""
                err_detail = j_send.get("detail") if isinstance(j_send, dict) else str(j_send)[:160]
                raise MuseAuthError(
                    f"Native /send-otp HTTP {r_send.status_code} ({err_type}): {err_detail}",
                    status_code=r_send.status_code,
                )

            loop = asyncio.get_running_loop()
            deadline = loop.time() + otp_timeout_sec
            otp_code: str | None = None
            while loop.time() < deadline:
                await asyncio.sleep(2.2)
                try:
                    msgs = await pickup.fetch_messages(
                        account.email,
                        password,
                        otp_pickup_url=otp_url,
                    )
                    for m in msgs:
                        if not m.otp_code or m.id in known_ids:
                            continue
                        if m.received_at is not None and m.received_at < otp_triggered_at:
                            continue
                        otp_code = m.otp_code
                        break
                    if otp_code:
                        break
                except Exception as poll_exc:
                    logger.debug("OTP poll retry for %s: %s", account.email, poll_exc)

            if not otp_code:
                raise MuseAuthError(f"Quá hạn {int(otp_timeout_sec)}s chờ mã OTP 6 số cho {account.email}")

            if on_otp_code is not None:
                try:
                    on_otp_code(otp_code)
                except Exception:
                    pass

            r_conf = await _post_native(
                "confirm-otp",
                {
                    "otp_code": otp_code,
                    "remember_device": True,
                    "security_key_related_origins": False,
                },
                csrf=csrf,
            )
            j_conf = self._safe_json(r_conf)
            if r_conf.status_code not in (200, 201, 302, 303):
                err_type = j_conf.get("type") if isinstance(j_conf, dict) else ""
                if err_type == "checkpointRequired":
                    raise MuseCaptchaError(f"Tài khoản {account.email} yêu cầu xác minh bổ sung (checkpointRequired)")
                raise MuseAuthError(
                    f"Native /confirm-otp HTTP {r_conf.status_code} ({err_type}) cho {account.email}",
                    status_code=r_conf.status_code,
                )

            if isinstance(j_conf, dict) and j_conf.get("registration_state") == "account_selection_required":
                accs_list = j_conf.get("accounts")
                if isinstance(accs_list, list) and accs_list and isinstance(accs_list[0], dict):
                    sel_id = accs_list[0].get("account_id")
                    if isinstance(sel_id, str) and sel_id:
                        await _post_native(
                            "select-account",
                            {
                                "account_id": sel_id,
                                "tos_seen": True,
                                "remember_device": True,
                                "security_key_related_origins": False,
                            },
                            csrf=csrf,
                        )

            clean_ck = {k: v for k, v in jar.items() if v and k not in EPHEMERAL_AUTH_COOKIES}
            if not clean_ck.get("hatch_sess"):
                raise MuseAuthError(f"Native /confirm-otp không cấp cookie hatch_sess cho {account.email}")

            sess_hdrs = {
                **base_hdrs,
                "Referer": f"{base_url}/thread/new",
                "Cookie": "; ".join(f"{k}={v}" for k, v in clean_ck.items()),
            }
            r_sess = await s.get(f"{base_url}/api/session?vm_state=live", headers=sess_hdrs)
            self._harvest_muse_cookie_jar(s, jar, exp_jar)
            clean_ck = {k: v for k, v in jar.items() if v and k not in EPHEMERAL_AUTH_COOKIES}
            j_sess = self._safe_json(r_sess)
            vm_id = j_sess.get("vm_id") if isinstance(j_sess, dict) else None
            if vm_id and str(j_sess.get("vm_state") or "").upper() != "DISABLED":
                try:
                    await s.post(
                        f"{base_url}/api/hatch/vm/wake",
                        headers={
                            **sess_hdrs,
                            "Cookie": "; ".join(f"{k}={v}" for k, v in clean_ck.items()),
                        },
                        data=json.dumps(
                            {"vm_id": vm_id, "retry_count": 0, "connect_attempt_id": str(uuid.uuid4())}
                        ),
                        timeout=12,
                    )
                    self._harvest_muse_cookie_jar(s, jar, exp_jar)
                    clean_ck = {k: v for k, v in jar.items() if v and k not in EPHEMERAL_AUTH_COOKIES}
                except Exception:
                    pass

            now_ts = int(time.time())
            clean_exp = {k: v for k, v in exp_jar.items() if k in clean_ck and v > 0}
            clean_exp.setdefault("hatch_sess", now_ts + 30 * 86400)
            if clean_ck.get(ONE_TAP_COOKIE):
                clean_exp.setdefault(ONE_TAP_COOKIE, now_ts + 90 * 86400)

            self.ensure_account_profile_dir(account)
            creds = SessionCredentials(cookies=clean_ck, cookies_exp=clean_exp)
            self.persist_credentials(account, creds)
            logger.info(
                "[Native HTTP OTP] Đăng nhập & kích hoạt thành công %s (One-Tap=%s, VM=%s)",
                account.email,
                "CÓ" if ONE_TAP_COOKIE in clean_ck else "KHÔNG",
                vm_id or "assigned",
            )
            return creds

    # ------------------------------------------------------------------
    # Mode 1: API Auto-Login via curl_cffi
    # ------------------------------------------------------------------
    async def login_api(self, account: Account) -> SessionCredentials:
        await self.vpn.ensure_safe_exit(account=account)
        password = self.crypto.decrypt(account.password_enc) if account.password_enc else ""
        if not password:
            raise MuseAuthError(f"Account {account.email} has no stored password for API login")

        if self.config.use_mock_muse:
            await asyncio.sleep(self.config.muse.mock_delay_sec)
            if "captcha" in account.email.lower():
                if self.captcha_hook is not None:
                    token = await self.captcha_hook({"email": account.email, "site": "mock"})
                    if token:
                        creds = self._make_mock_creds(account.email)
                        self.persist_credentials(account, creds)
                        return creds
                raise MuseCaptchaError(
                    f"Verification challenge triggered for {account.email}; use Manual Assist"
                )
            if password == "WRONG_PASS":
                raise MuseAuthError(f"Invalid credentials for {account.email}", status_code=401)
            creds = self._make_mock_creds(account.email)
            self.persist_credentials(account, creds)
            logger.info("[Mock] API login succeeded for %s", account.email)
            return creds

        # === REAL MUSE API LOGIN ENDPOINT ===
        proxy_url = self.vpn.resolve_account_proxy_url(account)
        login_url = f"{self.config.muse.base_url.rstrip('/')}/api/v1/auth/login"
        payload: dict[str, Any] = {
            "email": account.email,
            "password": password,
        }
        try:
            async with AsyncSession(
                impersonate="chrome",
                proxy=proxy_url,
                timeout=self.config.muse.request_timeout_sec,
            ) as session:
                resp = await session.post(login_url, json=payload)
                body = self._safe_json(resp)
                try:
                    classify_muse_response(resp.status_code, body)
                except MuseCaptchaError as cap_err:
                    if self.captcha_hook is None:
                        raise
                    challenge_token = await self.captcha_hook(
                        body if isinstance(body, dict) else {"raw": body}
                    )
                    if not challenge_token:
                        raise cap_err
                    payload["captcha_token"] = challenge_token
                    resp = await session.post(login_url, json=payload)
                    body = self._safe_json(resp)
                    classify_muse_response(resp.status_code, body)

                cookies_dict = {k: v for k, v in session.cookies.items()}
                refresh_tok = body.get("refresh_token") if isinstance(body, dict) else None
                access_tok = body.get("access_token") if isinstance(body, dict) else None
                creds = SessionCredentials(
                    cookies=cookies_dict,
                    refresh_token=refresh_tok,
                    access_token=access_tok,
                )
                self.persist_credentials(account, creds)
                logger.info("API login succeeded for %s", account.email)
                return creds
        except BaseException as exc:
            raise classify_transport_exception(exc) from exc

    # ------------------------------------------------------------------
    # Mode 2: Patchright Auto-Login (Isolated Profile + Human Jitter)
    # ------------------------------------------------------------------
    async def login_patchright(
        self,
        account: Account,
        headless: bool = True,
        *,
        force_real_browser: bool = False,
        on_otp_code: Callable[[str], Any] | None = None,
        interactive_timeout_sec: float = 240.0,
    ) -> SessionCredentials:
        await self.vpn.ensure_safe_exit(account=account, force_real=force_real_browser)
        profile_dir = self.ensure_account_profile_dir(account)
        password = self.crypto.decrypt(account.password_enc) if account.password_enc else ""
        otp_url = getattr(account, "otp_pickup_url", None)
        # No early raise: a manual Chrome sign-in may already live in this
        # profile; capture that session first (like CDP cookie sync).

        if self.config.use_mock_muse and not force_real_browser:
            # Simulate human jitter even in mock mode
            await asyncio.sleep(random.uniform(0.05, 0.15))
            if "captcha" in account.email.lower():
                raise MuseCaptchaError(
                    f"Interactive challenge detected in browser for {account.email}; open Manual Assist"
                )
            if password == "WRONG_PASS":
                raise MuseAuthError(f"Browser login rejected credentials for {account.email}", status_code=401)
            creds = self._make_mock_creds(account.email)
            self.persist_credentials(account, creds)
            logger.info("[Mock] Patchright login succeeded for %s (profile=%s)", account.email, profile_dir)
            return creds

        if headless and (not self.config.use_mock_muse or force_real_browser):
            try:
                return await self.login_native_http_otp(account, on_otp_code=on_otp_code)
            except MuseCaptchaError:
                raise
            except Exception as native_exc:
                logger.warning(
                    "Native HTTP OTP login fell back to Patchright browser for %s: %s",
                    account.email,
                    native_exc,
                )

        from patchright.async_api import async_playwright

        ctx_opts = self.vpn.build_patchright_context_options(
            profile_dir=profile_dir,
            account=account,
            headless=headless,
        )
        login_page_url = self.config.muse.base_url.rstrip("/")
        pickup = self._get_pickup_client()

        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(**ctx_opts)
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto(login_page_url, wait_until="domcontentloaded", timeout=45000)
                await asyncio.sleep(random.uniform(1.8, 2.8))

                # Fast check if profile already holds a valid authenticated session
                existing_creds = await self._extract_context_credentials(context, page)
                if any(k in existing_creds.cookies for k in self.AUTH_COOKIE_KEYS) or existing_creds.access_token:
                    self.persist_credentials(account, existing_creds)
                    logger.info("Existing authenticated browser session captured for %s", account.email)
                    return existing_creds

                if not password and not otp_url:
                    if headless:
                        raise MuseAuthError(
                            f"Tài khoản {account.email} chưa có phiên đăng nhập trong hồ sơ Chrome "
                            "và chưa lưu mật khẩu/link OTP. Hãy bấm Tự ĐN (hiện cửa sổ) hoặc "
                            "Mở hồ sơ Chrome riêng để đăng nhập một lần, đóng Chrome, rồi thử lại."
                        )
                    # Headed: wait for the user to sign in manually in this
                    # window, then capture cookies automatically.
                    logger.info("Waiting for manual sign-in in browser for %s", account.email)
                    loop = asyncio.get_running_loop()
                    deadline = loop.time() + interactive_timeout_sec
                    while loop.time() < deadline:
                        if not context.pages:
                            break
                        creds = await self._extract_context_credentials(context, context.pages[-1])
                        if any(k in creds.cookies for k in self.AUTH_COOKIE_KEYS) or creds.access_token:
                            self.persist_credentials(account, creds)
                            logger.info("Manual browser session captured for %s", account.email)
                            return creds
                        await asyncio.sleep(2.5)
                    raise MuseAuthError(
                        f"Hết thời gian chờ đăng nhập thủ công cho {account.email}. "
                        "Hãy đăng nhập xong trong cửa sổ Chrome rồi bấm Tự ĐN lại."
                    )

                if headless and await self._page_has_challenge(page):
                    raise MuseCaptchaError(
                        "Verification challenge present on login page; please use Manual Assist"
                    )

                otp_triggered_at = datetime.now(timezone.utc) - timedelta(seconds=45)
                need_otp_poll = True

                # Step-by-step automated flow verified against live muse.ai & meta.ai -> auth.meta.com DOM:
                #   - Fast-path on muse.ai: If "Log into Muse" SSO card is already shown for `account.email`,
                #     click the card's wide `Log in` button directly (no new OTP needed!).
                #   - Step 1: On muse.ai, `input[autocomplete*='username']` is right on landing page;
                #             on meta.ai, click visible top-right `Log in` button first.
                #   - Step 2 (auth.meta.com): If chooser appears, click "Use mobile number or email address".
                #   - Step 3: Type `account.email` into `input[autocomplete*='username']:visible` + click `Continue`.
                try:
                    active_pg = context.pages[-1] if context.pages else page
                    use_other_btn = active_pg.locator("button:has-text('Use another account'):visible").first
                    if await use_other_btn.count() > 0:
                        body_low = (await active_pg.inner_text("body")).lower()
                        if account.email.lower() in body_low:
                            await active_pg.locator("button:has-text('Log in'):visible").first.click(timeout=6000)
                            need_otp_poll = False
                            await asyncio.sleep(3.0)
                        else:
                            await use_other_btn.click(timeout=6000)
                            await asyncio.sleep(2.0)

                    if need_otp_poll:
                        email_sel = (
                            "input[autocomplete*='username']:visible, "
                            "input[type='email']:visible, "
                            "input[name='email']:visible, "
                            "input[autocomplete='email']:visible, "
                            "input[placeholder*='email' i]:visible, "
                            "input[aria-label*='email' i]:visible"
                        )

                        # Step 1: If email input is not directly on landing page (e.g. www.meta.ai), click visible Log in
                        active_pg = context.pages[-1] if context.pages else page
                        if await active_pg.locator(email_sel).count() == 0:
                            login_btn = active_pg.locator(
                                "button:has-text('Log in'):visible, "
                                "a:has-text('Log in'):visible, "
                                "[role='button']:has-text('Log in'):visible, "
                                "button:has-text('Sign in'):visible, "
                                "[role='button']:has-text('Sign in'):visible"
                            ).first
                            if await login_btn.count() > 0:
                                await login_btn.click(timeout=8000)
                                await asyncio.sleep(random.uniform(2.5, 3.8))

                        # Step 2: On auth.meta.com OIDC chooser, click "Use mobile number or email address" if shown
                        active_pg = context.pages[-1] if context.pages else page
                        if await active_pg.locator(email_sel).count() == 0:
                            use_email_btn = active_pg.locator(
                                "[role='button']:has-text('Use mobile number or email'):visible, "
                                "button:has-text('Use mobile number or email'):visible, "
                                "[role='button']:has-text('Continue with email'):visible, "
                                "button:has-text('Continue with email'):visible, "
                                "[role='button']:has-text('email'):visible"
                            ).first
                            if await use_email_btn.count() > 0:
                                await use_email_btn.click(timeout=8000)
                                await asyncio.sleep(random.uniform(1.8, 2.8))

                        # Step 3: Type email into visible username/email input & click Continue
                        active_pg = context.pages[-1] if context.pages else page
                        email_input = active_pg.locator(email_sel).first
                        await email_input.wait_for(state="visible", timeout=12000)
                        await email_input.click()
                        await email_input.fill("")
                        for ch in account.email:
                            await active_pg.keyboard.type(ch, delay=random.uniform(35, 90))
                        await asyncio.sleep(random.uniform(0.4, 0.8))

                        otp_triggered_at = datetime.now(timezone.utc) - timedelta(seconds=30)

                        pwd_loc = active_pg.locator("input[type='password']:visible, input[name='password']:visible").first
                        if password and await pwd_loc.count() > 0:
                            await pwd_loc.click()
                            for ch in password:
                                await active_pg.keyboard.type(ch, delay=random.uniform(40, 100))
                            await asyncio.sleep(random.uniform(0.4, 0.8))
                            await active_pg.locator("button[type='submit']:visible").first.click()
                        else:
                            cont_btn = active_pg.locator(
                                "button[type='submit']:visible, "
                                "[role='button']:has-text('Continue'):visible, "
                                "button:has-text('Continue'):visible, "
                                "button:has-text('Next'):visible, "
                                "[role='button']:has-text('Next'):visible"
                            ).first
                            if await cont_btn.count() > 0:
                                await cont_btn.click(timeout=8000)
                            else:
                                await active_pg.keyboard.press("Enter")
                            logger.info(
                                "Submitted email %s on %s; waiting for 6-digit OTP from %s...",
                                account.email,
                                active_pg.url.split("?")[0],
                                pickup.base_url,
                            )
                            await asyncio.sleep(3.5)
                except Exception as auto_exc:
                    if headless:
                        raise MuseAuthError(
                            f"Headless auto-login could not complete email step for {account.email}: {auto_exc}"
                        ) from auto_exc
                    logger.warning(
                        "Auto-form step interrupted for %s (%s); keeping SG Chrome open & watching OTP...",
                        account.email,
                        auto_exc,
                    )

                # Step 4 & 5: Poll mail.412559.xyz (using cached session cookie), auto-type 6-digit OTP
                # into `input[maxlength='6']:visible`, click `Continue`, and capture authenticated cookies!
                loop = asyncio.get_running_loop()
                wait_limit = 80.0 if headless else interactive_timeout_sec
                deadline = loop.time() + wait_limit
                last_mail_poll = 0.0
                seen_mail_ids: set[str] = set()
                typed_otps: set[str] = set()
                otp_submitted = False

                while loop.time() < deadline:
                    if not context.pages:
                        break
                    for pg in reversed(context.pages):
                        creds = await self._extract_context_credentials(context, pg)
                        has_known_key = any(k in creds.cookies for k in self.AUTH_COOKIE_KEYS) or bool(
                            creds.access_token
                        )
                        if has_known_key:
                            self.persist_credentials(account, creds)
                            logger.info(
                                "Patchright OTP login succeeded & encrypted %d cookies for %s",
                                len(creds.cookies),
                                account.email,
                            )
                            return creds

                    if need_otp_poll and not otp_submitted and (loop.time() - last_mail_poll) >= 4.5:
                        last_mail_poll = loop.time()
                        try:
                            msgs = await pickup.fetch_messages(
                                account.email,
                                password,
                                otp_pickup_url=otp_url,
                            )
                            # Pick newest matching OTP email arrived around/after trigger time
                            candidate_otp: str | None = None
                            for m in msgs:
                                if not m.otp_code or m.id in seen_mail_ids:
                                    continue
                                if m.received_at is not None and m.received_at < otp_triggered_at:
                                    continue
                                seen_mail_ids.add(m.id)
                                candidate_otp = m.otp_code
                                logger.info(
                                    "[OTP AUTO-PICKUP] %s -> Mã OTP 6 số mới: %s (%s)",
                                    account.email,
                                    candidate_otp,
                                    m.subject,
                                )
                                break

                            if candidate_otp:
                                if on_otp_code is not None:
                                    try:
                                        on_otp_code(candidate_otp)
                                    except Exception:
                                        pass
                                if candidate_otp not in typed_otps:
                                    filled = await self._try_fill_otp_on_pages(context.pages, candidate_otp)
                                    if filled:
                                        typed_otps.add(candidate_otp)
                                        otp_submitted = True
                                        await asyncio.sleep(3.0)
                        except Exception as poll_exc:
                            logger.warning("OTP poll warning for %s: %s", account.email, poll_exc)

                    # Post-OTP consent on auth.meta.com OR "Log into Muse" SSO card on muse.ai
                    if otp_submitted or not need_otp_poll:
                        active_pg = context.pages[-1]
                        act_url = (active_pg.url or "").lower()
                        try:
                            if "auth.meta.com" in act_url and await active_pg.locator("input:visible").count() == 0:
                                consent_btn = active_pg.locator(
                                    "[role='button']:has-text('Continue'):visible, "
                                    "[role='button']:has-text('Allow'):visible, "
                                    "button:has-text('Continue'):visible"
                                ).first
                                if await consent_btn.count() > 0:
                                    await consent_btn.click(timeout=3000)
                                    await asyncio.sleep(2.0)
                            elif "muse.ai" in act_url:
                                if await active_pg.locator("button:has-text('Use another account'):visible").count() > 0:
                                    card_btn = active_pg.locator("button:has-text('Log in'):visible").first
                                    if await card_btn.count() > 0:
                                        await card_btn.click(timeout=3000)
                                        await asyncio.sleep(2.5)
                        except Exception:
                            pass

                    await asyncio.sleep(1.0)

                if headless and await self._page_has_challenge(context.pages[-1]):
                    raise MuseCaptchaError(
                        "Verification challenge requested post-submit; please use Manual Assist"
                    )
                raise MuseAuthError(
                    f"Cửa sổ trình duyệt đã đóng hoặc hết thời gian chờ xác thực cho {account.email}"
                )
            finally:
                try:
                    await context.close()
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Mode 3: Manual Assist (Visible SG-Proxied Window for User OAuth/Login)
    # ------------------------------------------------------------------
    async def login_manual_assist(
        self,
        account: Account,
        timeout_sec: float = 300.0,
        *,
        force_real_browser: bool = False,
        on_otp_code: Callable[[str], Any] | None = None,
    ) -> SessionCredentials:
        """
        Launch a visible Patchright browser pre-bound to Singapore SOCKS5, SG Timezone & en-SG locale
        so the operator can complete Google OAuth or interactive login once. Automatically captures
        and Fernet-encrypts cookies/tokens into SQLite, then closes the window.
        """
        await self.vpn.ensure_safe_exit(account=account, force_real=force_real_browser)
        profile_dir = self.ensure_account_profile_dir(account)

        if self.config.use_mock_muse and not force_real_browser:
            await asyncio.sleep(self.config.muse.mock_delay_sec)
            creds = self._make_mock_creds(account.email)
            self.persist_credentials(account, creds)
            logger.info("[Mock] Manual Assist captured session for %s", account.email)
            return creds

        from patchright.async_api import async_playwright

        ctx_opts = self.vpn.build_patchright_context_options(
            profile_dir=profile_dir,
            account=account,
            headless=False,
        )
        start_url = self.config.muse.base_url.rstrip("/")
        mailbox_pwd = self.crypto.decrypt(account.password_enc) if account.password_enc else ""
        otp_url = getattr(account, "otp_pickup_url", None)
        pickup = self._get_pickup_client()
        opened_at = datetime.now(timezone.utc) - timedelta(seconds=30)
        seen_mail_ids: set[str] = set()

        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(**ctx_opts)
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto(start_url, wait_until="domcontentloaded", timeout=60000)
                logger.info(
                    "Manual Assist opened for %s (SG proxy enforced). Watching OTP box & %s...",
                    account.email,
                    pickup.base_url,
                )
                loop = asyncio.get_running_loop()
                deadline = loop.time() + timeout_sec
                last_mail_poll = 0.0
                while loop.time() < deadline:
                    if not context.pages:
                        break
                    active_page = context.pages[-1]
                    creds = await self._extract_context_credentials(context, active_page)
                    if any(k in creds.cookies for k in self.AUTH_COOKIE_KEYS) or creds.access_token:
                        self.persist_credentials(account, creds)
                        logger.info("Manual Assist captured and encrypted credentials for %s", account.email)
                        return creds

                    # Only poll OTP source when an OTP input field is visible on screen!
                    if (mailbox_pwd or otp_url) and (loop.time() - last_mail_poll) >= 5.0:
                        otp_box_visible = False
                        try:
                            otp_box_visible = (
                                await active_page.locator(
                                    "input[maxlength='6']:visible, input[autocomplete='one-time-code']:visible, input[name*='code' i]:visible"
                                ).count()
                                > 0
                            )
                        except Exception:
                            pass
                        if otp_box_visible:
                            last_mail_poll = loop.time()
                            try:
                                msgs = await pickup.fetch_messages(
                                    account.email,
                                    mailbox_pwd,
                                    otp_pickup_url=otp_url,
                                )
                                for m in msgs:
                                    if not m.otp_code or m.id in seen_mail_ids:
                                        continue
                                    if m.received_at is not None and m.received_at < opened_at:
                                        continue
                                    seen_mail_ids.add(m.id)
                                    logger.info(
                                        "[OTP AUTO-PICKUP] %s -> Mã OTP mới: %s (Subject: %s)",
                                        account.email,
                                        m.otp_code,
                                        m.subject,
                                    )
                                    if on_otp_code is not None:
                                        try:
                                            on_otp_code(m.otp_code)
                                        except Exception:
                                            pass
                                    await self._try_fill_otp_on_pages(context.pages, m.otp_code)
                                    break
                            except Exception:
                                pass
                    await asyncio.sleep(1.0)
                raise MuseAuthError(f"Manual Assist timed out or closed before authentication for {account.email}")
            finally:
                try:
                    await context.close()
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Silent Token / Session Refresh
    # ------------------------------------------------------------------
    async def refresh_session(self, account: Account) -> SessionCredentials:
        await self.vpn.ensure_safe_exit(account=account)
        refresh_token = (
            self.crypto.decrypt(account.refresh_token_enc) if account.refresh_token_enc else None
        )
        cookies = self.load_session_cookies(account)
        if not refresh_token and not cookies:
            raise MuseAuthError(
                f"Account {account.email} has neither refresh_token nor cookies to refresh",
                status_code=401,
            )

        if self.config.use_mock_muse:
            await asyncio.sleep(self.config.muse.mock_delay_sec)
            if refresh_token == "EXPIRED_REFRESH" or cookies.get("muse_session") == "UNREFRESHABLE":
                raise MuseAuthError(
                    f"Refresh token expired for {account.email}",
                    status_code=401,
                )
            creds = self._make_mock_creds(account.email)
            self.persist_credentials(account, creds)
            logger.info("[Mock] Silent session refresh succeeded for %s", account.email)
            return creds

        # === REAL MUSE TWO-TIER KEEPALIVE (48h hatch_vml + 30d/90d One-Tap Passwordless Renewal) ===
        proxy_url = self.vpn.resolve_account_proxy_url(account)
        base_url = self.config.muse.base_url.rstrip("/")
        cookies_exp = self.load_cookies_exp(account)
        one_tap_attempted = False

        if self.needs_one_tap_renewal(cookies, cookies_exp):
            one_tap_attempted = True
            try:
                cookies, cookies_exp = await self._renew_one_tap_http(
                    base_url=base_url,
                    cookies=cookies,
                    cookies_exp=cookies_exp,
                    proxy_url=proxy_url,
                )
                logger.info("[One-Tap Renewal] Đã gia hạn ngầm hatch_sess (+30 ngày) cho %s", account.email)
            except Exception as ot_exc:
                logger.debug("Pre-emptive One-Tap renewal skipped for %s: %s", account.email, ot_exc)

        session_url = f"{base_url}/api/session"
        try:
            async with AsyncSession(
                impersonate="chrome",
                proxy=proxy_url,
                timeout=self.config.muse.request_timeout_sec,
            ) as session:
                hdrs = {
                    "Accept": "application/json",
                    "Origin": base_url,
                    "Referer": f"{base_url}/thread/new",
                    "Cookie": "; ".join(
                        f"{k}={v}" for k, v in cookies.items() if v and k not in EPHEMERAL_AUTH_COOKIES
                    ),
                }
                resp = await session.get(session_url, headers=hdrs)

                # Passive 401 self-heal via __Host-hatch_one_tap without needing OTP!
                if resp.status_code == 401 and not one_tap_attempted and cookies.get(ONE_TAP_COOKIE):
                    one_tap_attempted = True
                    try:
                        cookies, cookies_exp = await self._renew_one_tap_http(
                            base_url=base_url,
                            cookies=cookies,
                            cookies_exp=cookies_exp,
                            proxy_url=proxy_url,
                        )
                        hdrs["Cookie"] = "; ".join(
                            f"{k}={v}" for k, v in cookies.items() if v and k not in EPHEMERAL_AUTH_COOKIES
                        )
                        resp = await session.get(session_url, headers=hdrs)
                        logger.info("[One-Tap 401 Self-Heal] Khôi phục hatch_sess không cần OTP cho %s", account.email)
                    except Exception as heal_exc:
                        logger.warning("One-Tap 401 self-heal failed for %s: %s", account.email, heal_exc)

                if resp.status_code == 200:
                    body = self._safe_json(resp)
                    merged_cookies = dict(cookies)
                    raw_jar: dict[str, str] = {}
                    self._harvest_muse_cookie_jar(session, raw_jar, cookies_exp)
                    for k, v in raw_jar.items():
                        if v and k not in EPHEMERAL_AUTH_COOKIES:
                            merged_cookies[k] = v
                    has_auth_cookie = any(k in merged_cookies for k in self.AUTH_COOKIE_KEYS)
                    explicitly_logged_out = isinstance(body, dict) and (
                        body.get("authenticated") is False
                        or body.get("error") == "unauthorized"
                        or str(body.get("status") or "").lower() in ("unauthenticated", "unauthorized", "logged_out")
                    )
                    if has_auth_cookie and not explicitly_logged_out:
                        # Best-effort VM wake so hatch_vml (+48h) stays rotated & workspace stays warm
                        vm_id = body.get("vm_id") if isinstance(body, dict) else None
                        if vm_id and str(body.get("vm_state") or "").upper() != "DISABLED":
                            try:
                                hdrs["Cookie"] = "; ".join(
                                    f"{k}={v}" for k, v in merged_cookies.items() if v
                                )
                                await session.post(
                                    f"{base_url}/api/hatch/vm/wake",
                                    headers={**hdrs, "Content-Type": "application/json"},
                                    json={"vm_id": vm_id, "retry_count": 0, "connect_attempt_id": str(uuid.uuid4())},
                                    timeout=12,
                                )
                                raw_wake: dict[str, str] = {}
                                self._harvest_muse_cookie_jar(session, raw_wake, cookies_exp)
                                for k, v in raw_wake.items():
                                    if v and k not in EPHEMERAL_AUTH_COOKIES:
                                        merged_cookies[k] = v
                            except Exception:
                                pass
                        creds = SessionCredentials(
                            cookies=merged_cookies,
                            refresh_token=refresh_token,
                            access_token=merged_cookies.get("access_token"),
                            cookies_exp=cookies_exp,
                        )
                        self.persist_credentials(account, creds)
                        logger.info("Live Muse /api/session (+48h hatch_vml) verified & refreshed for %s", account.email)
                        return creds
        except Exception as exc:
            logger.debug("Fast /api/session refresh probe fell back to browser check for %s: %s", account.email, exc)

        # Fallback: recover or click SSO Log-in inside the account's isolated Patchright profile
        if headless and (not self.config.use_mock_muse or force_real_browser):
            try:
                return await self.login_native_http_otp(account, on_otp_code=on_otp_code)
            except MuseCaptchaError:
                raise
            except Exception as native_exc:
                logger.warning(
                    "Native HTTP OTP login fell back to Patchright browser for %s: %s",
                    account.email,
                    native_exc,
                )

        from patchright.async_api import async_playwright

        profile_dir = self.ensure_account_profile_dir(account)
        ctx_opts = self.vpn.build_patchright_context_options(
            profile_dir=profile_dir,
            account=account,
            headless=True,
        )
        async with self.get_profile_lock(account.id):
            async with async_playwright() as pw:
                context = await pw.chromium.launch_persistent_context(**ctx_opts)
                try:
                    page = context.pages[0] if context.pages else await context.new_page()
                    await page.goto(f"{base_url}/", wait_until="domcontentloaded", timeout=45000)
                    await asyncio.sleep(3.0)

                    use_other = page.locator("button:has-text('Use another account'):visible")
                    login_btn = page.locator("button:has-text('Log in'):visible")
                    if await use_other.count() > 0 and await login_btn.count() > 0:
                        body_low = (await page.inner_text("body")).lower()
                        if account.email.lower() in body_low:
                            await login_btn.first.click(timeout=6000)
                            await asyncio.sleep(4.0)

                    composer = page.locator(
                        "textarea[aria-label='Message']:visible, textarea[placeholder*='Message' i]:visible"
                    )
                    if await composer.count() > 0:
                        creds = await self._extract_context_credentials(context, page)
                        if any(k in creds.cookies for k in self.AUTH_COOKIE_KEYS):
                            self.persist_credentials(account, creds)
                            logger.info("Browser profile session refreshed for %s", account.email)
                            return creds
                finally:
                    try:
                        await context.close()
                    except Exception:
                        pass

        raise MuseAuthError(
            f"Phiên đăng nhập Muse của {account.email} đã hết hạn và cần đăng nhập lại",
            status_code=401,
        )

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------
    def _make_mock_creds(self, email: str) -> SessionCredentials:
        tok = uuid.uuid4().hex[:16]
        return SessionCredentials(
            cookies={"muse_session": f"mock_sess_{tok}", "muse_user": email},
            refresh_token=f"mock_rt_{tok}",
            access_token=f"mock_at_{tok}",
        )

    @staticmethod
    def _safe_json(resp: Any) -> dict[str, Any] | str:
        try:
            data = resp.json()
            return data if isinstance(data, dict) else str(data)
        except Exception:
            return getattr(resp, "text", "") or ""

    @staticmethod
    async def _try_fill_otp_on_pages(pages: list[Any], otp_code: str) -> bool:
        for pg in reversed(pages):
            try:
                otp_input = pg.locator(
                    "input[maxlength='6']:visible, "
                    "input[autocomplete='one-time-code']:visible, "
                    "input[name*='code' i]:visible, "
                    "input[placeholder*='code' i]:visible, "
                    "input[aria-label*='code' i]:visible, "
                    "input[type='tel']:visible"
                ).first
                if await otp_input.count() > 0:
                    await otp_input.click()
                    await otp_input.fill("")
                    for digit in otp_code:
                        await pg.keyboard.type(digit, delay=random.uniform(55, 120))
                    await asyncio.sleep(random.uniform(0.5, 0.9))
                    confirm_btn = pg.locator(
                        "[role='button']:has-text('Continue'):visible, "
                        "button[type='submit']:visible, "
                        "button:has-text('Continue'):visible, "
                        "button:has-text('Next'):visible, "
                        "button:has-text('Confirm'):visible, "
                        "[role='button']:has-text('Next'):visible, "
                        "[role='button']:has-text('Confirm'):visible"
                    ).first
                    if await confirm_btn.count() > 0:
                        await confirm_btn.click(timeout=5000)
                    else:
                        await pg.keyboard.press("Enter")
                    return True
            except Exception:
                continue
        return False

    @staticmethod
    async def _page_has_challenge(page: Any) -> bool:
        selectors = (
            "iframe[src*='turnstile']",
            "iframe[src*='hcaptcha']",
            "iframe[src*='recaptcha']",
            "iframe[src*='arkoselabs']",
        )
        for sel in selectors:
            if await page.locator(sel).count() > 0:
                return True
        return False

    async def _renew_one_tap_http(
        self,
        *,
        base_url: str,
        cookies: dict[str, str],
        cookies_exp: dict[str, int],
        proxy_url: str,
    ) -> tuple[dict[str, str], dict[str, int]]:
        """
        Ported from czg86389-hub/muse2api `_renew_one_tap_with_proxy`:
        Silently renews `hatch_sess` (+30d) and `__Host-hatch_one_tap` (+90d) via Muse's native
        `/api/auth/native/{restart,saved-accounts,one-tap-login}` protocol over Singapore SOCKS5h.
        """
        import json
        import time

        if not cookies.get(ONE_TAP_COOKIE):
            raise MuseAuthError("Tài khoản chưa có cookie __Host-hatch_one_tap")

        flow_jar = {
            k: v
            for k, v in cookies.items()
            if v and k not in ("hatch_sess", "hatch_vml") and k not in EPHEMERAL_AUTH_COOKIES
        }
        flow_exp = {k: v for k, v in cookies_exp.items() if k in flow_jar}
        base_hdrs = {
            "Accept": "*/*",
            "Content-Type": "application/json",
            "Origin": base_url,
            "Referer": f"{base_url}/login",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
        }

        async with AsyncSession(impersonate="chrome", proxy=proxy_url, timeout=25) as s:
            async def _post_native(ep: str, payload: dict[str, Any], csrf: str | None = None) -> Any:
                h = dict(base_hdrs)
                if csrf:
                    h["X-Hatch-CSRF-Token"] = csrf
                h["Cookie"] = "; ".join(f"{k}={v}" for k, v in flow_jar.items() if v)
                r = await s.post(
                    f"{base_url}/api/auth/native/{ep}",
                    headers=h,
                    data=json.dumps(payload),
                    allow_redirects=False,
                )
                self._harvest_muse_cookie_jar(s, flow_jar, flow_exp)
                return r

            r_res = await _post_native("restart", {})
            if r_res.status_code not in (200, 201):
                raise MuseAuthError(f"One-Tap /restart HTTP {r_res.status_code}", status_code=r_res.status_code)
            j_res = self._safe_json(r_res)
            csrf_tok = j_res.get("csrf_token") if isinstance(j_res, dict) else None
            if not isinstance(csrf_tok, str) or not csrf_tok:
                raise MuseAuthError("One-Tap /restart không trả về csrf_token")

            saved_accs = j_res.get("saved_accounts") if isinstance(j_res, dict) else None
            if not isinstance(saved_accs, list) or not saved_accs:
                r_sav = await _post_native("saved-accounts", {}, csrf=csrf_tok)
                j_sav = self._safe_json(r_sav)
                saved_accs = j_sav.get("saved_accounts") if isinstance(j_sav, dict) else None

            cand = next(
                (
                    it
                    for it in (saved_accs or [])
                    if isinstance(it, dict)
                    and isinstance(it.get("saved_account_id"), str)
                    and it["saved_account_id"]
                    and it.get("one_tap_available", True) is not False
                ),
                None,
            )
            if not cand:
                raise MuseAuthError("Thẻ One-Tap không khả dụng trên tài khoản này")

            r_log = await _post_native(
                "one-tap-login",
                {"saved_account_id": cand["saved_account_id"], "security_key_related_origins": False},
                csrf=csrf_tok,
            )
            if r_log.status_code not in (200, 201, 302, 303) or not flow_jar.get("hatch_sess"):
                raise MuseAuthError(f"One-Tap login thất bại (HTTP {r_log.status_code})")

            now_ts = int(time.time())
            flow_exp["hatch_sess"] = now_ts + 30 * 86400
            if flow_jar.get(ONE_TAP_COOKIE):
                flow_exp[ONE_TAP_COOKIE] = now_ts + 90 * 86400

            merged_ck = {
                **{k: v for k, v in cookies.items() if k not in EPHEMERAL_AUTH_COOKIES},
                **{k: v for k, v in flow_jar.items() if v and k not in EPHEMERAL_AUTH_COOKIES},
            }
            merged_ce = {
                **{k: v for k, v in cookies_exp.items() if k not in EPHEMERAL_AUTH_COOKIES},
                **{k: v for k, v in flow_exp.items() if v > 0 and k not in EPHEMERAL_AUTH_COOKIES},
            }
            return merged_ck, merged_ce

    async def _extract_context_credentials(self, context: Any, page: Any) -> SessionCredentials:
        raw_cookies = await context.cookies()
        cookies_map: dict[str, str] = {}
        cookies_exp: dict[str, int] = {}
        for c in raw_cookies:
            if not isinstance(c, dict) or not c.get("name"):
                continue
            name = str(c["name"])
            if name in EPHEMERAL_AUTH_COOKIES:
                continue
            cookies_map[name] = str(c.get("value") or "")
            try:
                exp = int(float(c.get("expires") or 0))
                if exp > 0:
                    cookies_exp[name] = exp
            except (TypeError, ValueError):
                pass
        access_tok: str | None = None
        refresh_tok: str | None = None
        try:
            storage_tokens = await page.evaluate(
                """() => ({
                    access: window.localStorage.getItem('access_token') || window.localStorage.getItem('token'),
                    refresh: window.localStorage.getItem('refresh_token')
                })"""
            )
            if isinstance(storage_tokens, dict):
                access_tok = storage_tokens.get("access") or None
                refresh_tok = storage_tokens.get("refresh") or None
        except Exception:
            pass
        return SessionCredentials(
            cookies=cookies_map,
            refresh_token=refresh_tok,
            access_token=access_tok,
            cookies_exp=cookies_exp,
        )
