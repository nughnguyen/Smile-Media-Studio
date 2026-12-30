from __future__ import annotations

import argparse
import shutil
import struct
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
DIST_APP_DIR = DIST_DIR / "SmileMediaStudio"

SINGBOX_VERSION = "1.10.7"


def scrub_customer_storage(storage_dir: Path) -> None:
    """Ensure customer distribution ships with empty directories and zero pre-baked keys/DB."""
    if storage_dir.exists():
        shutil.rmtree(storage_dir)
    for sub in ("profiles", "characters", "outputs", "sfx", "custom_skills", "hma_ovpn"):
        (storage_dir / sub).mkdir(parents=True, exist_ok=True)


def stage_customer_config(dest: Path) -> Path:
    """Write a fresh default config.yaml for the customer package.

    ROOT/config.yaml is gitignored (it holds personal settings/keys), so it
    does not exist in a CI checkout — copying it crashed the release build
    right after PyInstaller finished, on both Windows and macOS. Always
    generate the fresh-install defaults instead of copying a developer's
    local config (which could also leak personal API keys) into installers.
    """
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from core.config import StudioConfig

    cfg = StudioConfig()
    # Match load_config()'s fresh-install defaults when no config exists yet.
    cfg.muse.use_mock_muse = False
    cfg.vpn.enabled = True
    cfg.vpn.provider = "any_vpn"
    cfg.vpn.require_sg_exit = False
    cfg.vpn.block_vn_exit = True
    cfg.vpn.enforce_mandatory_vpn = True
    dest.parent.mkdir(parents=True, exist_ok=True)
    cfg.save(dest)
    print(f"[Build] Staged fresh default config.yaml -> {dest}")
    return dest


def generate_windows_ico(dest_ico: Path) -> Path:
    """
    Synthesize a multi-resolution Windows `.ico` icon file (16, 32, 48, 64, 128, 256 px PNG frames)
    purely in Python + OpenCV with zero external icon tools required.
    """
    dest_ico.parent.mkdir(parents=True, exist_ok=True)
    logo_src = Path(__file__).resolve().parent / "assets" / "logo.png"
    if not logo_src.is_file():
        try:
            import base64 as _b64
            from assets.logo_data import LOGO_PNG_B64
            logo_src.parent.mkdir(parents=True, exist_ok=True)
            logo_src.write_bytes(_b64.b64decode(LOGO_PNG_B64))
        except Exception:
            pass
    if logo_src.is_file():
        canvas = cv2.imread(str(logo_src), cv2.IMREAD_UNCHANGED)
        if canvas.shape[2] == 3:
            canvas = cv2.cvtColor(canvas, cv2.COLOR_BGR2BGRA)
        canvas = cv2.resize(canvas, (512, 512), interpolation=cv2.INTER_AREA)
        sizes = (16, 32, 48, 64, 128, 256)
        png_payloads = []
        for px in sizes:
            scaled = cv2.resize(canvas, (px, px), interpolation=cv2.INTER_AREA)
            ok, png_buf = cv2.imencode(".png", scaled)
            if not ok:
                raise RuntimeError(f"Failed to encode {px}x{px} PNG frame for Windows .ico")
            png_payloads.append((px, png_buf.tobytes()))
        header = struct.pack("<HHH", 0, 1, len(png_payloads))
        offset = 6 + 16 * len(png_payloads)
        entries, blobs = [], []
        for px, data in png_payloads:
            entries.append(struct.pack("<BBBBHHII", 0 if px >= 256 else px,
                                       0 if px >= 256 else px, 0, 0, 1, 32, len(data), offset))
            blobs.append(data)
            offset += len(data)
        dest_ico.write_bytes(header + b"".join(entries) + b"".join(blobs))
        return dest_ico
    canvas = np.zeros((512, 512, 4), dtype=np.uint8)

    yy, xx = np.mgrid[0:512, 0:512].astype(np.float32)
    t = np.clip((xx + yy) / 1024.0, 0.0, 1.0)
    b_ch = (241 * (1.0 - t) + 212 * t).astype(np.uint8)
    g_ch = (102 * (1.0 - t) + 182 * t).astype(np.uint8)
    r_ch = (99 * (1.0 - t) + 6 * t).astype(np.uint8)

    mask = np.zeros((512, 512), dtype=np.uint8)
    margin, rad = 28, 108
    cv2.rectangle(mask, (margin + rad, margin), (512 - margin - rad, 512 - margin), 255, -1)
    cv2.rectangle(mask, (margin, margin + rad), (512 - margin, 512 - margin - rad), 255, -1)
    for cx, cy in (
        (margin + rad, margin + rad),
        (512 - margin - rad, margin + rad),
        (margin + rad, 512 - margin - rad),
        (512 - margin - rad, 512 - margin - rad),
    ):
        cv2.circle(mask, (cx, cy), rad, 255, -1, lineType=cv2.LINE_AA)

    canvas[:, :, 0] = b_ch
    canvas[:, :, 1] = g_ch
    canvas[:, :, 2] = r_ch
    canvas[:, :, 3] = mask

    tri = np.array([[196, 156], [196, 356], [362, 256]], dtype=np.int32)
    cv2.fillConvexPoly(canvas, tri, (255, 255, 255, 255), lineType=cv2.LINE_AA)

    sizes = (16, 32, 48, 64, 128, 256)
    png_payloads: list[tuple[int, bytes]] = []
    for px in sizes:
        scaled = cv2.resize(canvas, (px, px), interpolation=cv2.INTER_AREA)
        ok, png_buf = cv2.imencode(".png", scaled)
        if not ok:
            raise RuntimeError(f"Failed to encode {px}x{px} PNG frame for Windows .ico")
        png_payloads.append((px, png_buf.tobytes()))

    header = struct.pack("<HHH", 0, 1, len(png_payloads))
    offset = 6 + 16 * len(png_payloads)
    entries: list[bytes] = []
    blobs: list[bytes] = []
    for px, data in png_payloads:
        dim_byte = 0 if px >= 256 else px
        entries.append(
            struct.pack(
                "<BBBBHHII",
                dim_byte,
                dim_byte,
                0,
                0,
                1,
                32,
                len(data),
                offset,
            )
        )
        blobs.append(data)
        offset += len(data)

    dest_ico.write_bytes(header + b"".join(entries) + b"".join(blobs))
    return dest_ico


def ensure_windows_binaries(bin_dir: Path) -> None:
    """Bundle portable static Windows `ffmpeg.exe` and `sing-box.exe` into `bin/` before packaging."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        return

    # 1. Static FFmpeg via imageio_ffmpeg wheel
    target_ff = bin_dir / "ffmpeg.exe"
    if not target_ff.is_file():
        try:
            import imageio_ffmpeg

            static_ff = Path(imageio_ffmpeg.get_ffmpeg_exe())
            if static_ff.is_file():
                shutil.copy2(static_ff, target_ff)
                print(f"[Windows Build] Bundled portable static FFmpeg from imageio_ffmpeg ({static_ff.name})")
        except Exception as exc:
            print(f"[Windows Build] imageio_ffmpeg lookup note: {exc}")

    if not target_ff.is_file():
        sys_ff = shutil.which("ffmpeg")
        if sys_ff and Path(sys_ff).is_file():
            shutil.copy2(sys_ff, target_ff)
            print(f"[Windows Build] Staged FFmpeg from PATH ({sys_ff})")

    # 2. Portable sing-box.exe for Windows amd64
    target_sb = bin_dir / "sing-box.exe"
    if not target_sb.is_file():
        sb_zip = bin_dir / "_singbox_win.zip"
        sb_url = (
            f"https://github.com/SagerNet/sing-box/releases/download/v{SINGBOX_VERSION}/"
            f"sing-box-{SINGBOX_VERSION}-windows-amd64.zip"
        )
        try:
            print(f"[Windows Build] Downloading sing-box windows-amd64 from {sb_url}...")
            req = urllib.request.Request(sb_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
                sb_zip.write_bytes(resp.read())
            with zipfile.ZipFile(sb_zip, "r") as zf:
                for member in zf.infolist():
                    if member.filename.endswith("sing-box.exe"):
                        with zf.open(member) as src_f:
                            target_sb.write_bytes(src_f.read())
                        print("[Windows Build] Bundled sing-box.exe (amd64) successfully.")
                        break
        except Exception as exc:
            print(f"[Windows Build] Note: auto-download sing-box.exe skipped ({exc}).")
        finally:
            sb_zip.unlink(missing_ok=True)


def create_portable_zip(app_dir: Path) -> Path:
    """Package `dist/SmileMediaStudio/` into the Smile Media portable ZIP."""
    zip_path = DIST_DIR / "SmileMediaStudio-Windows-x64-Portable.zip"
    zip_path.unlink(missing_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_p in sorted(app_dir.rglob("*")):
            arc = Path("SmileMediaStudio") / file_p.relative_to(app_dir)
            if file_p.is_dir():
                # Preserve empty storage/* folders explicitly
                zf.writestr(arc.as_posix().rstrip("/") + "/", b"")
            else:
                zf.write(file_p, arcname=arc.as_posix())
    print(f"[Windows Build] Packaged Portable ZIP -> {zip_path} ({zip_path.stat().st_size:,} bytes)")
    return zip_path


def find_iscc_executable() -> Path | None:
    hit = shutil.which("iscc") or shutil.which("ISCC")
    if hit and Path(hit).is_file():
        return Path(hit)
    for cand in (
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ):
        if cand.is_file():
            return cand
    return None


def create_inno_setup_installer(app_dir: Path, ico_file: Path, *, require_iscc: bool = False) -> Path | None:
    """Compile the Smile Media one-click Windows installer."""
    iscc = find_iscc_executable()
    if iscc is None:
        msg = "[Windows Build] Inno Setup 6 (ISCC.exe) not found; skipping Setup.exe creation."
        if require_iscc:
            raise RuntimeError(msg)
        print(msg)
        return None

    iss_path = BUILD_DIR / "SmileMediaStudio.iss"
    src_glob = str(app_dir.resolve()) + r"\*"
    out_dir = str(DIST_DIR.resolve())
    ico_str = str(ico_file.resolve())

    iss_content = f"""; Smile Media Studio — Windows x64 Installer
[Setup]
AppId={{{{8E5F4D2A-7C91-4B8E-A3D1-9F6B2C4E8A10}}
AppName=Smile Media Studio
AppVersion=2.3.0
AppVerName=Smile Media Studio v2.3.0
AppPublisher=Smile Media
DefaultDirName={{localappdata}}\\Programs\\SmileMediaStudio
DefaultGroupName=Smile Media Studio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={out_dir}
OutputBaseFilename=SmileMediaStudio-Windows-x64-Setup
SetupIconFile={ico_str}
UninstallDisplayIcon={{app}}\\SmileMediaStudio.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng Smile Media Studio trên Desktop"; GroupDescription: "Biểu tượng truy cập nhanh:"

[Dirs]
Name: "{{app}}\\storage"
Name: "{{app}}\\storage\\profiles"
Name: "{{app}}\\storage\\characters"
Name: "{{app}}\\storage\\outputs"
Name: "{{app}}\\storage\\sfx"
Name: "{{app}}\\storage\\hma_ovpn"

[Files]
Source: "{src_glob}"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{{autoprograms}}\\Smile Media Studio"; Filename: "{{app}}\\SmileMediaStudio.exe"
Name: "{{autodesktop}}\\Smile Media Studio"; Filename: "{{app}}\\SmileMediaStudio.exe"; Tasks: desktopicon

[Run]
Filename: "{{app}}\\SmileMediaStudio.exe"; Description: "Mở Smile Media Studio sau khi cài đặt"; Flags: nowait postinstall skipifsilent
"""
    iss_path.write_text(iss_content, encoding="utf-8-sig")
    setup_exe = DIST_DIR / "SmileMediaStudio-Windows-x64-Setup.exe"
    setup_exe.unlink(missing_ok=True)
    subprocess.run([str(iscc), "/Q", str(iss_path)], check=True)
    if not setup_exe.is_file():
        raise RuntimeError(f"Expected Setup installer not created at {setup_exe}")
    print(f"[Windows Build] Packaged Setup EXE -> {setup_exe} ({setup_exe.stat().st_size:,} bytes)")
    return setup_exe


def build(
    *,
    clean: bool = False,
    package_zip: bool = True,
    package_setup: bool = True,
    require_setup: bool = False,
    smoke_test: bool = True,
) -> None:
    if sys.platform != "win32":
        raise RuntimeError("build_exe.py must be executed on Windows (use build_macos_app.py on macOS).")

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    ico_file = generate_windows_ico(BUILD_DIR / "SmileMediaStudio.ico")
    ensure_windows_binaries(ROOT / "bin")
    scrub_customer_storage(ROOT / "storage")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        *(["--clean"] if clean else []),
        "--onedir",
        "--windowed",
        "--name",
        "SmileMediaStudio",
        "--icon",
        str(ico_file),
        "--collect-binaries",
        "curl_cffi",
        "--collect-data",
        "cv2",
        "--collect-data",
        "edge_tts",
        "--collect-data",
        "patchright",
        "--hidden-import",
        "PySide6.QtSvg",
        "--hidden-import",
        "PySide6.QtMultimedia",
        "--hidden-import",
        "PySide6.QtMultimediaWidgets",
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.QtPdf",
        "--exclude-module",
        "PySide6.QtPdfWidgets",
        "--exclude-module",
        "PySide6.QtQml",
        "--exclude-module",
        "PySide6.QtQuick",
        "--exclude-module",
        "PySide6.Qt3DCore",
        "--exclude-module",
        "nicegui",
        "--exclude-module",
        "fastapi",
        "--exclude-module",
        "uvicorn",
        "--exclude-module",
        "starlette",
        "--exclude-module",
        "pytest",
        str(ROOT / "app.py"),
    ]
    print("[Windows Build] Running PyInstaller:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    exe_file = DIST_APP_DIR / "SmileMediaStudio.exe"
    if not exe_file.is_file():
        raise RuntimeError(f"Expected Windows executable not found at {exe_file}")

    stage_customer_config(DIST_APP_DIR / "config.yaml")

    dist_bin = DIST_APP_DIR / "bin"
    dist_bin.mkdir(parents=True, exist_ok=True)
    for exe_name in ("ffmpeg.exe", "sing-box.exe", "README.md"):
        src = ROOT / "bin" / exe_name
        if src.is_file():
            shutil.copy2(src, dist_bin / exe_name)

    dist_storage = DIST_APP_DIR / "storage"
    scrub_customer_storage(dist_storage)

    if smoke_test:
        res = subprocess.run([str(exe_file), "--smoke-test=1500"], cwd=str(DIST_APP_DIR), check=False, timeout=90)
        print(f"[Windows Build] Smoke-test exit code: {res.returncode}")
        # Always scrub storage after smoke-test so zero pre-baked .secret.key or DB ships to customers
        stage_customer_config(DIST_APP_DIR / "config.yaml")
        scrub_customer_storage(dist_storage)
        if res.returncode != 0:
            raise RuntimeError(f"Frozen SmileMediaStudio.exe smoke-test failed with exit code {res.returncode}")

    print(f"[Windows Build] SUCCESS (Clean Customer Edition) -> {exe_file} ({exe_file.stat().st_size:,} bytes)")

    if package_zip:
        create_portable_zip(DIST_APP_DIR)

    if package_setup:
        create_inno_setup_installer(DIST_APP_DIR, ico_file, require_iscc=require_setup)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build SmileMediaStudio.exe, Portable ZIP, and Setup EXE on Windows")
    parser.add_argument("--clean", action="store_true")
    parser.add_argument("--no-zip", action="store_true")
    parser.add_argument("--no-setup", action="store_true")
    parser.add_argument("--require-setup", action="store_true")
    parser.add_argument("--skip-smoke", action="store_true")
    args = parser.parse_args()
    build(
        clean=args.clean,
        package_zip=not args.no_zip,
        package_setup=not args.no_setup,
        require_setup=args.require_setup,
        smoke_test=not args.skip_smoke,
    )


if __name__ == "__main__":
    main()
