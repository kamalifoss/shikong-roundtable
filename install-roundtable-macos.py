#!/usr/bin/env python3
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
APPLICATIONS = Path.home() / "Applications"
LOG_DIR = Path.home() / "Library/Logs/时空圆桌"
LABEL = "local.kamalifoss.shikong-roundtable"
START_NAME = "时空圆桌"
APPS = {"start": START_NAME, "stop": "停止时空圆桌"}
LAUNCHER = "launch-macos.sh"


def build_app(staging, mode, name):
    bundle = staging / f"{name}.app"
    contents = bundle / "Contents"
    executable = contents / "MacOS/Launcher"
    executable.parent.mkdir(parents=True)
    resources = contents / "Resources"
    resources.mkdir()
    subprocess.run([
        "/usr/bin/clang", "-fobjc-arc", "-O2", "-framework", "AppKit",
        str(SOURCE / "launcher.m"), "-o", str(executable),
    ], check=True)
    launcher = APPLICATIONS / f"{START_NAME}.app" / "Contents/Resources" / LAUNCHER
    info = {
        "CFBundleIdentifier": f"{LABEL}.{mode}",
        "CFBundleName": name,
        "CFBundleDisplayName": name,
        "CFBundleExecutable": "Launcher",
        "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1",
        "LSUIElement": True,
        "LauncherScript": str(launcher),
        "LauncherAction": mode,
    }
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))

    if mode == "start":
        shutil.copyfile(SOURCE / "launch-roundtable-macos.sh", resources / LAUNCHER)
        settings = {
            name: value for name, value in os.environ.items()
            if name in {"ROUNDTABLE_PORT", "ROUNDTABLE_VAULT", "ROUNDTABLE_OUTPUT_DIR",
                        "ROUNDTABLE_CARD_DIR", "ROUNDTABLE_ASSET_DIR", "ROUNDTABLE_MODEL",
                        "ROUNDTABLE_LONG_MODEL"}
        }
        (resources / "web-url").write_text(
            subprocess.check_output([sys.executable, str(SOURCE / "roundtable.py"), "--print-web-url"],
                                    cwd=SOURCE, text=True).strip() + "\n", encoding="utf-8")
        agent = {
            "Label": LABEL,
            "ProgramArguments": [sys.executable, "-u", "-B", str(SOURCE / "roundtable.py"), "--web", "--no-open"],
            "WorkingDirectory": str(SOURCE),
            "EnvironmentVariables": settings,
            "RunAtLoad": True,
            "StandardOutPath": str(LOG_DIR / "server.log"),
            "StandardErrorPath": str(LOG_DIR / "server.log"),
        }
        (resources / f"{LABEL}.plist").write_bytes(plistlib.dumps(agent))

    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", bundle], check=True)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", bundle], check=True)
    return bundle


def install():
    subprocess.run([sys.executable, "-B", "-c", "import dotenv"], check=True)
    APPLICATIONS.mkdir(exist_ok=True)
    for name in APPS.values():
        target = APPLICATIONS / f"{name}.app"
        if target.exists() or target.is_symlink():
            raise SystemExit(f"已存在同名应用，请先备份移走后再安装：{target}")

    with tempfile.TemporaryDirectory(prefix=".roundtable-install-", dir=APPLICATIONS) as staging_dir:
        staged = [build_app(Path(staging_dir), mode, name) for mode, name in APPS.items()]
        installed = []
        try:
            for bundle in staged:
                target = APPLICATIONS / bundle.name
                if target.exists() or target.is_symlink():
                    raise FileExistsError(target)
                bundle.rename(target)
                installed.append((target, bundle))
        except OSError:
            for target, bundle in reversed(installed):
                target.rename(bundle)
            raise
        for target, _ in installed:
            print(target)


if __name__ == "__main__":
    install()
