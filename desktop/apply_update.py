"""Windows MSI handoff for the installed IELTS Speaking Practice application."""
from contextlib import contextmanager, ExitStack
import ctypes
from ctypes import wintypes
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid


NAMESPACE = uuid.UUID("07a1cc63-5a82-4866-8890-c42fbf791821")
PRODUCT_NAME = "IELTS Speaking Practice"
INSTALL_FOLDER = "IELTS Speaking Workbench"
PROFILE_FOLDER = "IELTS Speaking Workbench"
MANUFACTURER = "Wondering Works"
ASSET_PREFIX = "IELTS-Speaking-Practice"
RETRY_SECONDS = 24 * 60 * 60
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
msi = ctypes.WinDLL("msi", use_last_error=True)
kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                               wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
kernel.CreateFileW.restype = wintypes.HANDLE
kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
INVALID_HANDLE = ctypes.c_void_p(-1).value
DWORD = wintypes.DWORD
PW = ctypes.POINTER(DWORD)
msi.MsiOpenDatabaseW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, PW)
msi.MsiDatabaseOpenViewW.argtypes = (DWORD, wintypes.LPCWSTR, PW)
msi.MsiViewExecute.argtypes = (DWORD, DWORD)
msi.MsiViewFetch.argtypes = (DWORD, PW)
msi.MsiRecordGetStringW.argtypes = (DWORD, DWORD, wintypes.LPWSTR, PW)
msi.MsiGetProductInfoExW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, DWORD, wintypes.LPCWSTR, wintypes.LPWSTR, PW)
msi.MsiCloseHandle.argtypes = (DWORD,)


def local_data():
    path = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 28, None, 0, path):
        raise OSError("Cannot locate Windows local application data")
    return Path(path.value)


def install_root():
    return local_data() / "Programs" / INSTALL_FOLDER


def cache_dir():
    return local_data() / PROFILE_FOLDER / "Updates"


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", value):
        raise ValueError("Invalid application version")
    result = tuple(map(int, value.split(".")))
    if result[0] > 255 or result[1] > 255 or result[2] > 65535:
        raise ValueError("Version exceeds Windows Installer limits")
    return result


def guid(label):
    return "{" + str(uuid.uuid5(NAMESPACE, label)).upper() + "}"


def win_file(path, access, share, disposition, flags=0x80):
    handle = kernel.CreateFileW(str(path), access, share, None, disposition, flags, None)
    if handle == INVALID_HANDLE:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


@contextmanager
def startup_gate(profile):
    # A shared OS handle stays locked across the old process, helper and MSI upgrade.
    # Windows releases it even when either process crashes.
    profile.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 2
    while True:
        try:
            handle = win_file(profile / "startup.lock", 0x80000000 | 0x40000000, 0, 4)
            break
        except OSError as exc:
            if exc.winerror not in (32, 33):
                raise
            if time.monotonic() >= deadline:
                yield None
                return
            time.sleep(.05)
    try:
        yield handle
    finally:
        kernel.CloseHandle(handle)


def asset_path(release, sha):
    version(release)
    if not re.fullmatch("[0-9a-f]{64}", sha):
        raise ValueError("Invalid package digest")
    return cache_dir() / sha / f"{ASSET_PREFIX}-{release}-Windows-x64.msi"


@contextmanager
def locked_read(path):
    # The installer can read this exact file but Windows rejects writes and replacement.
    handle = win_file(path, 0x80000000, 1, 3)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "rb") as stream:
        yield stream


@contextmanager
def msi_handle(function, *args):
    result = DWORD()
    error = function(*args, ctypes.byref(result))
    if error:
        raise OSError(error, "Could not inspect Windows Installer metadata")
    try:
        yield result
    finally:
        msi.MsiCloseHandle(result)


def msi_string(fn, *args):
    chars = DWORD(0)
    error = fn(*args, "", ctypes.byref(chars))
    if error == 0:
        return ""
    if error != 234 or chars.value > 1024 * 1024:
        raise OSError(error, "Windows Installer metadata unavailable")
    buf = ctypes.create_unicode_buffer(chars.value + 1)
    chars.value = len(buf)
    error = fn(*args, buf, ctypes.byref(chars))
    if error:
        raise OSError(error, "Cannot read Windows Installer metadata")
    return buf.value


def column(db, query):
    with msi_handle(msi.MsiDatabaseOpenViewW, db, query) as view:
        if msi.MsiViewExecute(view, 0):
            raise ValueError("Invalid installer metadata")
        record = DWORD()
        error = msi.MsiViewFetch(view, ctypes.byref(record))
        if error == 259:
            return None
        if error:
            raise OSError(error, "Unable to read a Windows Installer row")
        try:
            return msi_string(msi.MsiRecordGetStringW, record, 1)
        finally:
            msi.MsiCloseHandle(record)


def registered_package(release):
    # MSIINSTALLCONTEXT_USERUNMANAGED excludes machine-wide and other-users' products.
    cached = msi_string(msi.MsiGetProductInfoExW, guid("Product/" + release), None, 2, "LocalPackage")
    if not cached or not Path(cached).is_file():
        raise ValueError("Expected a registered current-user installation")
    return Path(cached)


def package_terms(path, release):
    with msi_handle(msi.MsiOpenDatabaseW, str(path), None) as db:
        def prop(key):
            return column(db, f"SELECT `Value` FROM `Property` WHERE `Property`='{key}'")
        if (prop("ProductName") != PRODUCT_NAME or prop("Manufacturer") != MANUFACTURER or
                prop("ProductVersion") != release or prop("UpgradeCode") != guid("Upgrade") or
                prop("ProductCode") != guid("Product/" + release) or prop("ALLUSERS") not in (None, "")):
            raise ValueError("Installer identity or installation scope changed")
        terms = column(db, "SELECT `Text` FROM `Control` WHERE `Dialog_`='WelcomeEulaDlg' "
                       "AND `Control`='LicenseText' AND `Type`='ScrollableText'")
        if not terms or not terms.startswith("{\\rtf"):
            raise ValueError("Cannot verify the installer agreement")
        return terms


def system_installer():
    folder = ctypes.create_unicode_buffer(32768)
    length = kernel.GetSystemDirectoryW(folder, len(folder))
    if not 0 < length < len(folder):
        raise OSError("Cannot locate the Windows Installer service")
    return Path(folder.value) / "msiexec.exe"


def install(current, release, sha, size):
    if version(release) <= version(current) or not 0 < size <= 256 * 1024 * 1024:
        raise ValueError("Invalid update candidate")
    candidate = asset_path(release, sha)
    # Freeze both parent directories against renames before opening the file for msiexec.
    if candidate.resolve(strict=True) != candidate:
        raise ValueError("Unexpected staged file location")
    cache = win_file(candidate.parent.parent, 0, 3, 3, 0x02000000)
    try:
        parent = win_file(candidate.parent, 0, 3, 3, 0x02000000)
        try:
            with locked_read(candidate) as contents:
                if (candidate.resolve(strict=True) != candidate or os.fstat(contents.fileno()).st_size != size
                        or hashlib.file_digest(contents, "sha256").hexdigest() != sha):
                    raise ValueError("Staged installer bytes differ from the official release")
                if package_terms(registered_package(current), current) != package_terms(candidate, release):
                    return "terms"
                result = subprocess.run([system_installer(), "/i", candidate, "/qn", "/norestart",
                                         "MSIRESTARTMANAGERCONTROL=Disable"], check=False)
                if result.returncode != 0:
                    return "failed"
                registered_package(release)
                return "updated"
        finally:
            kernel.CloseHandle(parent)
    finally:
        kernel.CloseHandle(cache)


def write_state(cache, digest, status):
    path = cache / "last-attempt.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"digest":digest, "time":time.time(), "status":status}), encoding="ascii")
    tmp.replace(path)


def last_attempt(cache):
    try:
        raw = (cache / "last-attempt.json").read_text(encoding="ascii")
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and type(parsed.get("time")) in (int, float):
            return parsed
    except (OSError, ValueError):
        pass
    return {}


def begin_handoff(proof, current, gate, *, window_pid):
    cache = cache_dir()
    if asset_path(proof.version, proof.sha256) != proof.path or version(proof.version) <= version(current):
        return False
    previous = last_attempt(cache)
    if previous.get("digest") == proof.sha256 and time.time() - previous["time"] < RETRY_SECONDS:
        return False
    # Run independently of the installed interpreter and DLLs, which the MSI must replace.
    work = cache / ("handoff-" + uuid.uuid4().hex)
    work.mkdir()
    runtime = install_root() / "runtime"
    shutil.copytree(runtime, work / "runtime")
    helper = work / "apply_update.py"
    for name in ("apply_update.py", "update_feed.py", "app_version.py"):
        shutil.copyfile(install_root() / name, work / name)
    with ExitStack() as resources:
        wait_handles = []
        for pid in (os.getpid(), window_pid):
            handle = kernel.OpenProcess(0x00100000, True, pid)
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            resources.callback(kernel.CloseHandle, handle)
            wait_handles.append(handle)
        os.set_handle_inheritable(gate, True)
        resources.callback(os.set_handle_inheritable, gate, False)
        startup = subprocess.STARTUPINFO(lpAttributeList={"handle_list":[*wait_handles, gate]})
        write_state(cache, proof.sha256, "pending")
        subprocess.Popen([work / "runtime/python.exe", "-I", "-B", helper, *map(str, wait_handles), str(gate),
                          current, proof.version, proof.sha256, str(proof.size)], cwd=work,
                         startupinfo=startup, close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return True


def clear_old_helpers(cache):
    if not cache.is_dir():
        return
    for work in cache.glob("handoff-*"):
        if (re.fullmatch("handoff-[0-9a-f]{32}", work.name) and not work.is_symlink()
                and work.resolve() == work and work.is_dir()):
            # Only remove known files from our previous copied interpreter and helper.
            for item in [*(work / name for name in ("apply_update.py", "update_feed.py", "app_version.py")),
                         *(work / "runtime" / p.name for p in
                        (install_root() / "runtime").glob("*") if p.is_file())]:
                try:
                    if item.resolve() == item and item.is_file():
                        item.unlink()
                except OSError:
                    pass
            for folder in (work / "runtime", work):
                try:
                    folder.rmdir()
                except OSError:
                    pass


def run_helper(parent, window, gate, current, release, sha, size):
    status = "failed"
    try:
        if kernel.WaitForSingleObject(parent, 30000) == 0 and kernel.WaitForSingleObject(window, 30000) == 0:
            # Re-establish the authority in this process before using any handoff arguments.
            import update_feed
            from app_version import VERSION, PREVIEW
            proof = update_feed.verified_staged_update(cache_dir(), VERSION, allow_preview=PREVIEW)
            if (current == VERSION and proof and proof.version == release and proof.sha256 == sha
                    and proof.size == size and proof.path == asset_path(release, sha)):
                status = install(current, release, sha, size)
    except (OSError, ValueError):
        pass
    finally:
        kernel.CloseHandle(parent)
        kernel.CloseHandle(window)
    try:
        write_state(cache_dir(), sha, status)
    except OSError:
        pass
    # Installation and its receipt are complete. The relaunched window can check
    # immediately even if this helper is descheduled just after process creation.
    kernel.CloseHandle(gate)
    root = install_root()
    native = root / "IELTS-Speaking-Practice.exe"
    if native.is_file():
        subprocess.Popen([native], cwd=root)
    else:
        # A failed migration may leave the browser-based MSI installed.
        subprocess.Popen([root / "runtime/python.exe", "-B", "-X", "utf8", root / "open_workbench.py"],
                         cwd=root, creationflags=subprocess.CREATE_NEW_CONSOLE)


if __name__ == "__main__":
    parent, window, gate, current, release, sha, size = sys.argv[1:]
    run_helper(int(parent), int(window), int(gate), current, release, sha, int(size))
