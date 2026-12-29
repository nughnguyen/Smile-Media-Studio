# Smile Media Studio

Smile Media Studio is a Windows/macOS desktop app that combines an AI video-generation workspace with a multi-platform scheduling workflow in one place.

## Main sections

- **Tạo video AI** is the Smile Media Studio workspace: job scheduler, account pool, characters, gallery, and export tools. Each Muse account can use its own visible Chrome profile. The user signs in directly; Smile Media Studio does not ask for or store the Muse password.
- **Lên lịch đăng** imports multiple MP4/MOV files, skips duplicate files by SHA-256, spreads selected videos across a date range, stores Page tokens encrypted, and sends scheduled Reels through Meta Graph API.
- Without a validated VPN, the app opens on **Lên lịch đăng**. The AI video workspace remains behind its VPN gate and tells the user to connect and validate a VPN first.

Facebook Page publishing requires an authorized Page access token and Meta permissions `pages_manage_posts`, `pages_read_engagement`, and `pages_show_list`. The application does not automate Facebook personal profiles. TikTok requires an approved Content Posting API app and audit; its adapter is reserved but not enabled. Instagram and X also remain disabled until their approved API credentials are configured.

## License plans

- One free trial per device, valid for 7 days.
- 30 days: 299,000 VND.
- Lifetime: 799,000 VND.

The activation screen shows the device ID and a copy button. Customers send the device ID to the Smile Media admin over Zalo, receive a key, then paste that key into the app. The app verifies an RSA-signed license and keeps an encrypted local copy for offline use until the signed expiry.

## Run from source

```powershell
python -m pip install -r requirements.txt
python app.py
```

## Build

```powershell
python build_exe.py --clean --require-setup
```

On macOS, run `python build_macos_app.py --clean`.

## License service setup (administrator)

1. Open a Google Sheet, select **Extensions → Apps Script**, and paste `apps-script/Code.gs`.
2. Run **Smile Media Studio → Khởi tạo / nâng cấp bảng license**.
3. Add the complete PKCS#8 signing key as the Script Property `PRIVATE_KEY`. Keep it on the server; never package it with the app.
4. Deploy the script as a Web App and set the endpoint in `core/licensing.py` to its `/exec` URL. The app's embedded RSA public key must match the server key.
5. Create 30-day or lifetime keys from the Sheet menu for a customer's device ID.

Do not put keys, Page tokens, or private signing material in source control.

## Automatic updates

Open **Smile Media Studio → Kiểm tra cập nhật** once and enter the public GitHub repository as `owner/repository`. The app then checks GitHub Releases at startup, verifies the asset SHA-256 when GitHub provides it, and offers to download/install a newer release.

