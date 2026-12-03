"""Build a per-user Windows x64 MSI. Requires Windows and Python 3.11+ to build."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import uuid
from xml.etree import ElementTree as ET
from zipfile import ZipFile


DESKTOP = Path(__file__).resolve().parent
ROOT = DESKTOP.parent
sys.path.insert(0, str(ROOT))
from app_version import VERSION
PYTHON = "python-3.13.17-embed-amd64.zip"
WEBVIEW = "webview2-1.0.4370.26.zip"
WIX = "wix314-binaries.zip"
ASSETS = {
    PYTHON: ("https://www.python.org/ftp/python/3.13.17/" + PYTHON,
             "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"),
    WEBVIEW: ("https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.4370.26/microsoft.web.webview2.1.0.4370.26.nupkg",
              "1c0dacac84b70109b3fd42f90c53a0ba942abc3a87590d7a4e0ccd86e4a06cf4"),
    WIX: ("https://github.com/wixtoolset/wix3/releases/download/wix3141rtm/" + WIX,
          "6ac824e1642d6f7277d0ed7ea09411a508f6116ba6fae0aa5f2c7daa2ff43d31"),
}
APP_FILES = ("app_version.py", "IELTS Speaking.html", "serve_examiner.py", "speaking_assessment.py", "assessment_source.py",
             "key_settings.py", "local_bank.py", "import_studio.py", "bank_evidence.py", "realtime_voice.py",
             "talk_history.py", "talk_assessment.py", "recording_locations.py", "practice_history.py", "bank_transfer.py",
             "seasonal_merge.py", "seasonal-catalog-2026-09.json", "recall-2026-09.json",
             "recall-overlap-2026-09.json", "shared-practice-2026-09.json", "question-fingerprints-2026-09.json",
             "shared-bank-2026-09.json",
             "exam-catalog-2026-09.json", "public-source-links.json", "BANK_IMPORT.md", "INSTALL.md", "LICENSE", "THIRD_PARTY_NOTICES.md")
NOTICE_FILES = ("Python-3.13.17-Windows.txt", "Python-3.13.17-Library-Notices.rst",
                "Python-Windows-Binary-Conditions.txt", "WiX-3.14.1-LICENSE.txt",
                "WebView2-SDK-LICENSE.txt", "WebView2-SDK-NOTICE.txt", "WebView2-Linking-Permission.md",
                "Speaking-Studio-LICENSE.txt", "Speaking-Studio-CONTENT_NOTICE.md")
NAMESPACE = uuid.UUID("07a1cc63-5a82-4866-8890-c42fbf791821")


def guid(value):
    return str(uuid.uuid5(NAMESPACE, value)).upper()


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def get_asset(cache, name):
    target = cache / name
    url, expected = ASSETS[name]
    if target.exists() and digest(target) == expected:
        return target
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        with urllib.request.urlopen(url, timeout=120) as source, tmp_path.open("wb") as dest:
            shutil.copyfileobj(source, dest)
        if digest(tmp_path) != expected:
            raise ValueError("Unexpected dependency checksum: " + name)
        tmp_path.replace(target)
    finally:
        tmp_path.unlink(missing_ok=True)
    return target


def make_icon(path):
    # Multisize uncompressed ICO, with the examiner's original four microphone bars.
    images = []
    for size in (16, 24, 32, 48, 64):
        pixels = bytearray()
        for y in range(size - 1, -1, -1):
            for x in range(size):
                u, v = (x + .5) / size, (y + .5) / size
                radius = .20
                dx = max(radius - u, u - 1 + radius, 0)
                dy = max(radius - v, v - 1 + radius, 0)
                opaque = dx * dx + dy * dy <= radius * radius
                bar = any(abs(u - cx) <= .038 and abs(v - .5) <= h
                          for cx, h in ((.30,.10),(.43,.23),(.56,.29),(.69,.17)))
                pixels.extend((188, 243, 228, 255) if bar else (63, 83, 32, 255 if opaque else 0))
        mask = bytes(((size + 31) // 32) * 4 * size)
        header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(pixels), 0, 0, 0, 0)
        images.append((size, header + pixels + mask))
    offset = 6 + 16 * len(images)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    for size, bits in images:
        directory.extend(struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(bits), offset))
        offset += len(bits)
    path.write_bytes(directory + b"".join(bits for _, bits in images))


def prepare_stage(stage, cache):
    subprocess.run([sys.executable, "-B", str(ROOT / "build.py"), "--shell-only"], check=True)
    for name in APP_FILES:
        shutil.copyfile(ROOT / name, stage / name)
    for name in ("open_workbench.py", "update_feed.py", "apply_update.py"):
        shutil.copyfile(DESKTOP / name, stage / name)
    (stage / "licenses").mkdir()
    for name in NOTICE_FILES:
        shutil.copyfile(ROOT / "licenses" / name, stage / "licenses" / name)
    runtime = stage / "runtime"
    runtime.mkdir()
    with ZipFile(cache / PYTHON) as archive:
        archive.extractall(runtime)
    # The isolated interpreter can import only its own libraries and the installed application.
    (runtime / "python313._pth").write_text("python313.zip\n.\n..\n", encoding="ascii")
    with ZipFile(cache / WEBVIEW) as sdk:
        for name in ("LICENSE", "NOTICE"):
            installed = stage / "licenses" / ("WebView2-SDK-" + name + ".txt")
            # Git may normalize line endings in the checked-in notice.
            if installed.read_text(encoding="utf-8-sig").splitlines() != sdk.read(name + ".txt").decode("utf-8-sig").splitlines():
                raise ValueError("WebView2 SDK notice differs from the pinned package: " + name)
            installed.write_bytes(sdk.read(name + ".txt"))
        for name in ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"):
            (stage / name).write_bytes(sdk.read("lib/net462/" + name))
        (stage / "WebView2Loader.dll").write_bytes(sdk.read("runtimes/win-x64/native/WebView2Loader.dll"))
    make_icon(stage / "workbench.ico")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    version_source = stage.parent / "Version.cs"
    version_source.write_text(
        'using System.Reflection;\n[assembly: AssemblyVersion("' + VERSION + '.0")]\n'
        '[assembly: AssemblyFileVersion("' + VERSION + '.0")]\n', encoding="ascii")
    subprocess.run([compiler, "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                    "/out:" + str(stage / "IELTS-Speaking-Practice.exe"), "/win32icon:" + str(stage / "workbench.ico"),
                    "/win32manifest:" + str(DESKTOP / "app.manifest"), "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                    "/r:" + str(stage / "Microsoft.Web.WebView2.Core.dll"), "/r:" + str(stage / "Microsoft.Web.WebView2.WinForms.dll"),
                    "/resource:" + str(DESKTOP / "appearance.js") + ",Appearance.js", version_source,
                    DESKTOP / "Program.cs", DESKTOP / "ProcessJob.cs", DESKTOP / "DesktopPreferences.cs"], check=True)


def author_msi(stage, wxs):
    wix = ET.Element("Wix", xmlns="http://schemas.microsoft.com/wix/2006/wi")
    node = ET.SubElement
    product = node(wix, "Product", Id=guid("Product/" + VERSION), Name="IELTS Speaking Practice", Language="1033",
                   Version=VERSION, Manufacturer="Wondering Works", UpgradeCode=guid("Upgrade"))
    node(product, "Package", InstallerVersion="500", Compressed="yes", InstallScope="perUser", InstallPrivileges="limited")
    node(product, "MajorUpgrade", DowngradeErrorMessage="A newer version is already installed.")
    node(product, "MediaTemplate", EmbedCab="yes", CompressionLevel="high")
    node(product, "Condition", Message="This application requires 64-bit Windows.").text = "Installed OR VersionNT64"
    node(product, "Condition", Message="For unattended installation, read the Microsoft runtime conditions in licenses/Python-Windows-Binary-Conditions.txt and set ACCEPTWINDOWSTERMS=1 to accept them.").text = (
        'Installed OR WIX_UPGRADE_DETECTED OR ACTION="ADMIN" OR UILevel=5 OR ACCEPTWINDOWSTERMS="1"')
    tree = node(product, "Directory", Id="TARGETDIR", Name="SourceDir")
    base = node(tree, "Directory", Id="LocalAppDataFolder")
    programs = node(base, "Directory", Id="UserPrograms", Name="Programs")
    app = node(programs, "Directory", Id="INSTALLDIR", Name="IELTS Speaking Workbench")
    desktop = node(tree, "Directory", Id="DesktopFolder")
    menu = node(tree, "Directory", Id="ProgramMenuFolder")
    runtime = node(app, "Directory", Id="EmbeddedPython", Name="runtime")
    notices = node(app, "Directory", Id="LicenseNotices", Name="licenses")
    directories = {stage: app, stage / "runtime": runtime, stage / "licenses": notices}
    feature = node(product, "Feature", Id="Workbench", Title="IELTS Speaking Practice", Level="1")
    for file in sorted(p for p in stage.rglob("*") if p.is_file()):
        rel = file.relative_to(stage).as_posix()
        ident = hashlib.sha256(rel.encode()).hexdigest()[:20]
        component = node(directories[file.parent], "Component", Id="C" + ident, Guid=guid(rel), Win64="yes")
        node(component, "File", Id="F" + ident, Source=str(file), Name=file.name)
        # Per-user component key paths keep repair/uninstall scoped to its installing account.
        node(component, "RegistryValue", Root="HKCU", Key="Software\\Wondering Works\\Speaking Workbench\\Install\\Files",
             Name=ident, Type="integer", Value="1", KeyPath="yes")
        if file.name == "open_workbench.py":
            for directory in ("EmbeddedPython", "LicenseNotices", "INSTALLDIR", "UserPrograms"):
                node(component, "RemoveFolder", Id="Cleanup" + directory, Directory=directory, On="uninstall")
        node(feature, "ComponentRef", Id=component.get("Id"))
    node(product, "Icon", Id="Workbench.ico", SourceFile=str(stage / "workbench.ico"))
    node(product, "Property", Id="ARPPRODUCTICON", Value="Workbench.ico")
    for folder, identifier in ((desktop, "Desktop"), (menu, "StartMenu")):
        component = node(folder, "Component", Id=identifier+"Link", Guid=guid(identifier))
        shortcut = node(component, "Shortcut", Id=identifier+"Shortcut", Name="IELTS Speaking Practice", Target="[INSTALLDIR]IELTS-Speaking-Practice.exe",
                        WorkingDirectory="INSTALLDIR", Icon="Workbench.ico")
        node(shortcut, "ShortcutProperty", Key="System.AppUserModel.ID", Value="WonderingWorks.Speaking.Examiner")
        node(component, "RegistryValue", Root="HKCU", Key="Software\\Wondering Works\\Speaking Workbench\\Install", Name=identifier,
             Type="integer", Value="1", KeyPath="yes")
        node(feature, "ComponentRef", Id=component.get("Id"))
    node(product, "UIRef", Id="WixUI_Minimal")
    ET.ElementTree(wix).write(wxs, encoding="utf-8", xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=len(ASSETS)) as pool:
        list(pool.map(lambda name: get_asset(args.cache, name), ASSETS))
    with tempfile.TemporaryDirectory(prefix="ielts-msi-") as build:
        work = Path(build)
        stage = work / "payload"
        stage.mkdir()
        prepare_stage(stage, args.cache)
        wix = work / "wix"
        with ZipFile(args.cache / WIX) as archive:
            archive.extractall(wix)
        source = work / "workbench.wxs"
        author_msi(stage, source)
        obj = work / "workbench.wixobj"
        subprocess.run([wix / "candle.exe", "-nologo", "-arch", "x64", "-out", obj, source], check=True)
        agreement = work / "agreement.rtf"
        template = (DESKTOP / "distribution.rtf").read_text(encoding="ascii")
        terms = (stage / "licenses/Python-Windows-Binary-Conditions.txt").read_text(encoding="ascii")
        escaped = terms.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
        marker = "@PYTHON_WINDOWS_BINARY_CONDITIONS@"
        if template.count(marker) != 1:
            raise ValueError("The installer agreement must include the Windows runtime conditions")
        agreement.write_text(template.replace(marker, escaped.replace("\n", r"\par " + "\n")), encoding="ascii")
        built = work / ("IELTS-Speaking-Practice-" + VERSION + "-Windows-x64.msi")
        subprocess.run([wix / "light.exe", "-nologo", "-ext", str(wix / "WixUIExtension.dll"), "-cultures:en-us",
                        "-dWixUILicenseRtf=" + str(agreement),
                        "-out", built, obj], check=True)
        target = args.output / built.name
        shutil.copyfile(built, target)
        print(f"{target.name}: {target.stat().st_size} bytes, SHA256 {digest(target)}")


if __name__ == "__main__":
    main()
