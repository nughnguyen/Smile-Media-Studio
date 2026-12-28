from __future__ import annotations

import asyncio
import json
from pathlib import Path

from sqlmodel import select

from core.config import load_config
from core.crypto import CryptoManager
from core.database import Account, Database
from engine.importers import bulk_import_accounts_text
from muse.mail_pickup import MailPickupClient, extract_otp_from_text, parse_direct_pickup_endpoint


def test_cardshop_four_dash_bulk_import_and_encryption(tmp_path: Path) -> None:
    cfg = load_config(tmp_path / "config.yaml")
    db = Database(cfg.db_path)
    db.init_db()
    crypto = CryptoManager(cfg.secret_key_path)

    cardshop_payload = """
    demo_user_01@example.test----DemoPassAlpha01
    demo_user_02@example.test----DemoPassBravo02
    demo_user_03@example.test----DemoPassCharlie03----103.253.145.10:1080
    colon_user@example.test:ColonPass99
    """
    try:
        stats = bulk_import_accounts_text(
            cardshop_payload,
            config=cfg,
            db=db,
            crypto=crypto,
        )
        assert stats == {"created": 4, "updated": 0, "errors": 0}

        with db.session() as sess:
            accs = sess.exec(select(Account).order_by(Account.id)).all()
        assert len(accs) == 4
        assert accs[0].email == "demo_user_01@example.test"
        assert crypto.decrypt(accs[0].password_enc) == "DemoPassAlpha01"
        assert accs[2].proxy_id is not None
        assert crypto.decrypt(accs[3].password_enc) == "ColonPass99"

        # Verify passwordless labeled card-shop format (`账号：...----验证码网址：https://xingxuanai.shop/a/...`)
        xingxuan_payload = (
            "账号：demo_otp_user@example.test----验证码网址：https://xingxuanai.shop/a/demo_otp_user@example.test"
            "----本号自带邀请码(这是本号自己的邀请码，无需您填写)：DEMO01----【登录必看教程】\n"
            "【登录必看教程：末尾独立说明行不会报错】\n"
        )
        stats_xx = bulk_import_accounts_text(xingxuan_payload, config=cfg, db=db, crypto=crypto)
        assert stats_xx == {"created": 1, "updated": 0, "errors": 0}
        with db.session() as sess:
            xx_acc = sess.exec(select(Account).where(Account.email == "demo_otp_user@example.test")).first()
        assert xx_acc is not None
        assert xx_acc.otp_pickup_url == "https://xingxuanai.shop/a/demo_otp_user@example.test"
        assert xx_acc.note == "Invite: DEMO01"
        assert (
            parse_direct_pickup_endpoint(xx_acc.otp_pickup_url)
            == "https://xingxuanai.shop/api/v1/code/demo_otp_user%40example.test?format=json"
        )
    finally:
        db.dispose()


def test_extract_otp_from_real_meta_muse_email_formats() -> None:
    # Exact formats measured from mail.412559.xyz inbox
    c1 = extract_otp_from_text(
        "Use code 217094 to log in",
        "Meta Hi James, You can log into your Meta Account by entering the following code. Login code 217094",
    )
    assert c1 == "217094"

    c2 = extract_otp_from_text(
        "Your confirmation code for Meta Account email change",
        "Enter the following confirmation code to continue: Confirmation code 677587 Thanks, The Meta team",
    )
    assert c2 == "677587"


async def test_mail_pickup_client_origin_header_429_retry_and_new_otp_polling() -> None:
    """
    Run an in-process mock of mail.412559.xyz enforcing Origin header check, HTTP 429 rate-limit
    on first attempt, and new message arrival for poll_for_new_otp().
    """
    state = {
        "login_calls": 0,
        "messages": [
            {
                "id": "861785",
                "from": "notification@email.meta.com",
                "subject": "Use code 217094 to log in",
                "received_at": "2026-12-24T06:53:04.246Z",
                "text": "Login code 217094",
                "attachment_count": 0,
            }
        ],
    }

    async def handle_mail_http(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_hdr = await reader.readuntil(b"\r\n\r\n")
            hdr_text = raw_hdr.decode("utf-8", errors="replace")
            lines = hdr_text.split("\r\n")
            req_line = lines[0]
            method, path, _ = req_line.split(" ", 2)
            headers = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            clen = int(headers.get("content-length", "0"))
            if clen > 0:
                await reader.readexactly(clen)

            def _reply(status: int, status_text: str, obj: dict) -> bytes:
                b = json.dumps(obj).encode("utf-8")
                return (
                    f"HTTP/1.1 {status} {status_text}\r\n"
                    f"Content-Type: application/json\r\n"
                    f"Content-Length: {len(b)}\r\n"
                    f"Connection: close\r\n\r\n"
                ).encode("ascii") + b

            if method == "POST" and path == "/api/login":
                # Enforce Origin check just like real mail.412559.xyz!
                if "origin" not in headers:
                    writer.write(_reply(403, "Forbidden", {"detail": "请求来源无效"}))
                else:
                    state["login_calls"] += 1
                    if state["login_calls"] == 1:
                        writer.write(_reply(429, "Too Many Requests", {"detail": "rate limit"}))
                    else:
                        writer.write(_reply(200, "OK", {"email": "test@412559.xyz"}))
            elif method == "GET" and path == "/api/messages":
                writer.write(_reply(200, "OK", {"messages": state["messages"], "next_before": None}))
            else:
                writer.write(_reply(404, "Not Found", {"detail": "not found"}))
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    srv = await asyncio.start_server(handle_mail_http, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]

    try:
        client = MailPickupClient(base_url=f"http://127.0.0.1:{port}", timeout_sec=5.0)
        known = await client.snapshot_message_ids("test@412559.xyz", "secret")
        assert known == {"861785"}

        # Simulate Meta sending a brand-new OTP 0.1s later
        async def _deliver_new_otp() -> None:
            await asyncio.sleep(0.1)
            state["messages"].insert(
                0,
                {
                    "id": "899999",
                    "from": "notification@email.meta.com",
                    "subject": "Use code 904512 to log in",
                    "received_at": "2026-12-25T14:35:00.000Z",
                    "text": "Login code 904512",
                    "attachment_count": 0,
                },
            )

        t = asyncio.create_task(_deliver_new_otp())
        fresh_msg = await client.poll_for_new_otp(
            "test@412559.xyz",
            "secret",
            known_ids=known,
            timeout_sec=5.0,
            poll_interval_sec=0.05,
        )
        await t
        assert fresh_msg.id == "899999"
        assert fresh_msg.otp_code == "904512"
    finally:
        srv.close()
        await srv.wait_closed()
