"""Build the shareable single-file installer for 迷路的keyflow.

This script is intentionally offline-friendly for this repository:

* PyInstaller and Pillow come from the base Python installation;
* the application runtime packages come from the KeyFlow .venv (via PYTHONPATH);
* the installer itself is compiled with the Windows-bundled .NET Framework csc.exe.

Run with the base Python that has PyInstaller and Pillow installed, for example:

    C:\\Users\\Lenovo\\AppData\\Local\\Programs\\Python\\Python313\\python.exe packaging\\build_release.py

The resulting files are written to ``release/``.  Bump APP_VERSION in
``keyflow/model.py`` and run this script again to produce a new installer and
new latest.json for the optional in-app updater.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
RELEASE = ROOT / "release"
VERSION_RE = re.compile(r'^APP_VERSION\s*=\s*"([^"]+)"', re.MULTILINE)
NAME_RE = re.compile(r'^APP_NAME\s*=\s*"([^"]+)"', re.MULTILINE)


def app_info() -> tuple[str, str]:
    text = (ROOT / "keyflow" / "model.py").read_text(encoding="utf-8")
    version = VERSION_RE.search(text)
    name = NAME_RE.search(text)
    if not version or not name:
        raise RuntimeError("无法从 keyflow/model.py 读取 APP_VERSION / APP_NAME")
    return version.group(1), name.group(1)


def find_runtime_site_packages() -> Path:
    candidates = []
    if os.environ.get("KEYFLOW_RUNTIME_SITE_PACKAGES"):
        candidates.append(Path(os.environ["KEYFLOW_RUNTIME_SITE_PACKAGES"]))
    candidates.append(Path.home() / "Desktop" / "脚本" / "KeyFlow" / ".venv" / "Lib" / "site-packages")
    candidates.append(Path.home() / "Desktop" / "脚本" / "KeyFlow" / ".venv" / "Lib" / "site-packages")
    for candidate in candidates:
        if (candidate / "PySide6").exists():
            return candidate.resolve()
    raise SystemExit("找不到 KeyFlow 运行时 site-packages；请设置 KEYFLOW_RUNTIME_SITE_PACKAGES 或 --runtime-site-packages。")


def run(cmd: list[str], *, cwd: Path | None = None, env: dict | None = None) -> None:
    print(">", " ".join(str(part) for part in cmd))
    result = subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env)
    if result.returncode != 0:
        raise SystemExit(f"命令失败（退出码 {result.returncode}）")


def find_csc() -> Path:
    for path in (
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
    ):
        if path.exists():
            return path
    raise SystemExit("找不到 Windows 自带的 .NET Framework csc.exe，无法构建安装器。")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_icon(env: dict) -> Path:
    icon = ROOT / "keyflow" / "assets" / "app.ico"
    run([sys.executable, str(ROOT / "packaging" / "generate_icon.py")], cwd=ROOT, env=env)
    if not icon.exists():
        raise SystemExit("图标生成失败：缺少 keyflow/assets/app.ico")
    return icon


def build_pyinstaller(runtime: Path, env: dict) -> Path:
    dist_root = BUILD / "pyinstaller" / "dist"
    work_root = BUILD / "pyinstaller" / "work"
    spec_root = BUILD / "pyinstaller" / "spec"
    shutil.rmtree(BUILD / "pyinstaller", ignore_errors=True)
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed", "--onedir",
        "--name", "MiluDeKeyFlow",
        "--icon", str(ROOT / "keyflow" / "assets" / "app.ico"),
        "--distpath", str(dist_root),
        "--workpath", str(work_root),
        "--specpath", str(spec_root),
        "--paths", str(runtime),
        "--add-data", f"{ROOT / 'keyflow' / 'assets'};keyflow/assets",
        "--collect-all", "numpy",
        "--collect-submodules", "pynput",
        "--collect-submodules", "mss",
        "--hidden-import", "winrt.windows.media.ocr",
        "--hidden-import", "winrt.windows.graphics.imaging",
        "--hidden-import", "winrt.windows.storage.streams",
        "--hidden-import", "winrt.windows.globalization",
        "--hidden-import", "winrt.windows.foundation",
        "--hidden-import", "winrt.windows.foundation.collections",
        str(ROOT / "app.py"),
    ]
    run(command, cwd=ROOT, env=env)
    app_dir = dist_root / "MiluDeKeyFlow"
    if not (app_dir / "MiluDeKeyFlow.exe").exists():
        raise SystemExit(f"PyInstaller 输出不完整：{app_dir}")
    return app_dir


def compile_uninstaller(csc: Path, stage: Path, icon: Path, version: str, name: str) -> Path:
    (stage / "BuildInfo.cs").write_text(
        "namespace KeyFlowInstaller\n"
        "{\n"
        "    internal static class BuildInfo\n"
        "    {\n"
        f"        public const string Version = \"{version}\";\n"
        f"        public const string DisplayName = \"{name}\";\n"
        "        public const string ExeName = \"MiluDeKeyFlow.exe\";\n"
        "        public const string InstallDirName = \"MiluDeKeyFlow\";\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    shutil.copy2(ROOT / "packaging" / "installer" / "Uninstaller.cs", stage / "Uninstaller.cs")
    shutil.copy2(ROOT / "packaging" / "installer" / "Program.cs", stage / "Program.cs")
    shutil.copy2(ROOT / "packaging" / "installer" / "installer.manifest", stage / "installer.manifest")
    shutil.copy2(icon, stage / "app.ico")
    uninstaller = stage / "KeyFlowUninstall.exe"
    references = [
        "/r:System.dll", "/r:System.Core.dll", "/r:System.Drawing.dll",
        "/r:System.Windows.Forms.dll", "/r:System.IO.Compression.dll",
        "/r:System.IO.Compression.FileSystem.dll",
    ]
    run([
        str(csc), "/nologo", "/utf8output", "/codepage:65001",
        "/target:winexe", "/win32icon:app.ico",
        "/win32manifest:installer.manifest",
        *references,
        f"/out:{uninstaller.name}",
        "BuildInfo.cs", "Uninstaller.cs",
    ], cwd=stage)
    if not uninstaller.exists():
        raise SystemExit("卸载程序编译失败")
    return uninstaller


def make_app_zip(app_dir: Path, destination: Path) -> None:
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(app_dir.rglob("*")):
            rel = path.relative_to(app_dir)
            if rel.parts and rel.parts[0].lower() == "data":
                continue
            if path.is_dir():
                continue
            archive.write(path, rel.as_posix())


def compile_installer(csc: Path, stage: Path, app_zip: Path) -> Path:
    installer = stage / "MiluDeKeyFlow-Setup.exe"
    references = [
        "/r:System.dll", "/r:System.Core.dll", "/r:System.Drawing.dll",
        "/r:System.Windows.Forms.dll", "/r:System.IO.Compression.dll",
        "/r:System.IO.Compression.FileSystem.dll",
    ]
    run([
        str(csc), "/nologo", "/utf8output", "/codepage:65001",
        "/target:winexe", "/win32icon:app.ico",
        "/win32manifest:installer.manifest",
        "/resource:app.zip,KeyFlow.App.zip",
        *references,
        f"/out:{installer.name}",
        "BuildInfo.cs", "Program.cs",
    ], cwd=stage)
    if not installer.exists():
        raise SystemExit("安装器编译失败")
    return installer


def release_readme(name: str, version: str, setup_name: str) -> str:
    return (
        f"{name} {version} 分享与更新说明\n"
        "================================\n\n"
        f"安装：双击 {setup_name}，按提示完成安装。安装到当前用户目录，不需要管理员权限；\n"
        "启动应用时仍会按需弹出 UAC 管理员权限确认。\n\n"
        "升级：以后发布新版本时，直接把新版本安装包发给使用者，双击运行即可原地覆盖升级，\n"
        "不需要先卸载；安装目录中的 data 文件夹（项目、素材、设置）会保留。\n\n"
        "程序内一键更新（可选）：\n"
        "1. 把这个文件夹里的 latest.json 和安装包放到同一个 HTTPS 网站目录、共享文件夹，\n"
        "   或者发布到 GitHub Release（latest.json 需要作为 Release 附件上传）。\n"
        "2. 打开应用 → 设置 → 软件更新，把 latest.json 的网址或文件夹路径填为更新源。\n"
        "   GitHub Actions 自动构建的安装包已经默认使用 \n"
        "   https://github.com/<owner>/<repo>/releases/latest/download/latest.json。\n"
        "3. 之后点击主界面顶部的下载箭头按钮，选中新版本后点“下载并安装”，程序会自动校验\n"
        "   SHA-256、退出、静默升级并重新打开。\n"
        "   latest.json 需要包含 version、url、sha256、notes 字段；url 可以是安装包文件名或地址。\n\n"
        "卸载：Windows“已安装的应用”中可卸载，或运行安装目录下的 KeyFlowUninstall.exe。\n"
        "卸载默认保留 data 文件夹中的项目数据。\n\n"
        "注意：安装包未使用代码签名证书，首次运行可能被 Windows SmartScreen 提示为未知发布者，\n"
        "请确认文件来源后选择“更多信息 → 仍要运行”。\n"
    )


def main() -> int:
    version, name = app_info()
    runtime_arg = None
    notes = ""
    update_source_arg = None
    args = sys.argv[1:]
    index = 0
    while index < len(args):
        if args[index] == "--runtime-site-packages" and index + 1 < len(args):
            runtime_arg = args[index + 1]
            index += 2
        elif args[index] == "--notes" and index + 1 < len(args):
            notes = args[index + 1]
            index += 2
        elif args[index] == "--update-source" and index + 1 < len(args):
            update_source_arg = args[index + 1]
            index += 2
        else:
            index += 1
    runtime = Path(runtime_arg).resolve() if runtime_arg else find_runtime_site_packages()
    update_source = update_source_arg
    if not update_source:
        repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
        if repository:
            update_source = f"https://github.com/{repository}/releases/latest/download/latest.json"
    update_source = (update_source or "").strip()
    (ROOT / "keyflow" / "build_defaults.py").write_text(
        "# Generated by packaging/build_release.py. Do not commit.\n"
        f"DEFAULT_UPDATE_SOURCE = {update_source!r}\n",
        encoding="utf-8",
    )
    print(f"Building {name} {version}")
    print("default update source:", update_source or "(not configured)")
    print("runtime site-packages:", runtime)
    print("python:", sys.executable)

    BUILD.mkdir(exist_ok=True)
    env = os.environ.copy()
    current_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(runtime) + (os.pathsep + current_pythonpath if current_pythonpath else "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYINSTALLER_CONFIG_DIR"] = str(BUILD / "pyinstaller_cache")

    icon = build_icon(env)
    app_dir = build_pyinstaller(runtime, env)

    stage = BUILD / "installer"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    csc = find_csc()
    uninstaller = compile_uninstaller(csc, stage, icon, version, name)
    shutil.copy2(uninstaller, app_dir / uninstaller.name)

    app_zip = stage / "app.zip"
    make_app_zip(app_dir, app_zip)
    installer = compile_installer(csc, stage, app_zip)

    RELEASE.mkdir(exist_ok=True)
    # GitHub normalizes non-ASCII release asset names (for example it drops
    # Chinese characters), so keep the installer filename ASCII to ensure the
    # url in latest.json and the uploaded Release asset always match.
    setup_name = f"MiluDeKeyFlow-Setup-{version}.exe"
    setup_path = RELEASE / setup_name
    shutil.copy2(installer, setup_path)
    digest = sha256_file(setup_path)
    manifest = {
        "version": version,
        "url": setup_name,
        "sha256": digest,
        "size": setup_path.stat().st_size,
        "notes": notes,
    }
    (RELEASE / "latest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (RELEASE / "SHA256SUMS.txt").write_text(f"{digest}  {setup_name}\n", encoding="utf-8")
    (RELEASE / "README.txt").write_text(release_readme(name, version, setup_name), encoding="utf-8")
    icon_preview = ROOT / "keyflow" / "assets" / "app_icon.png"
    if icon_preview.exists():
        shutil.copy2(icon_preview, RELEASE / "app_icon.png")
    print("installer:", setup_path)
    print("sha256:", digest)
    print("size:", setup_path.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
