"""Store the desktop API key using current-user Windows Data Protection."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def path():
    return Path(os.environ["LOCALAPPDATA"]) / "IELTS Speaking Workbench" / "Settings" / "openai-key.dpapi"


def protect(data, *, decrypt=False):
    # Omitting CRYPTPROTECT_LOCAL_MACHINE restricts decryption to this Windows user.
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    blob_ptr = ctypes.POINTER(Blob)
    fn.argtypes = (blob_ptr, ctypes.c_void_p, blob_ptr, ctypes.c_void_p, ctypes.c_void_p,
                   wintypes.DWORD, blob_ptr)
    fn.restype = wintypes.BOOL
    local_free = ctypes.WinDLL("kernel32", use_last_error=True).LocalFree
    local_free.argtypes = (ctypes.c_void_p,)
    local_free.restype = ctypes.c_void_p
    memory = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(memory, ctypes.c_void_p))
    output = Blob()
    try:
        if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
            raise OSError(ctypes.get_last_error(), "Windows could not access the protected key.")
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(memory, 0, len(memory))
        if output.data:
            ctypes.memset(output.data, 0, output.size)
            local_free(output.data)
