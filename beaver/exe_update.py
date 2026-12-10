"""Self-update for the frozen Windows .exe (v0.8.2).

The git-based update in ``update_check.py`` only works when the app
is run from a git clone (``git pull origin main``). The .exe from
GitHub Releases has no ``.git`` folder, so that check always answers
"Nie je git repozitár" there. This module is the .exe path instead:
it asks the GitHub Releases API for the latest release, and if a
newer version exists it downloads the new ``CONVERTOR-APP.exe``
and swaps it over the running one — in place.

User rules for this update, all enforced here:
- ONE .exe, same folder, same filename (``CONVERTOR-APP.exe``).
  The download goes to a temporary file (``CONVERTOR-APP.update``,
  NOT an .exe) in the same folder, and the swap is a ``move /Y``
  over the original. No second .exe is ever left behind.
- NOTHING is deleted. The swap only overwrites the .exe itself.
  A failed download or size check deletes only our own temporary
  file and leaves the old .exe completely untouched.
- SETTINGS ARE NEVER TOUCHED. The settings file lives outside the
  app folder (``~/.convertor-app/settings.json`` — on Windows
  ``C:\\Users\\hopin\\.convertor-app\\settings.json``). This module
  never reads it, never writes it, never migrates it and never
  resets it. ``beaver/settings.py`` is not changed by this update
  at all — the swap only replaces the .exe file itself.

How the swap works on Windows: a running .exe cannot overwrite
itself, so the app writes a small helper ``.bat`` next to the .exe,
launches it, and quits. The helper waits until the app process
has exited, moves the staged file over the original .exe, starts
the new .exe, and deletes the helper itself. The app must NOT
also call the old ``spawn_restart()`` on this path — the helper
does the launch.

Stdlib only (urllib, json, subprocess, os, sys, pathlib, tempfile),
no new dependency, no git involved. Every function is best-effort
and never raises: a network error, a bad response or a failed
download returns an ``offline`` / failure result, never an
exception, so the app can never crash because of an update check.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from .update_check import local_version, parse_version

RELEASES_API_URL = (
    "https://api.github.com/repos/Battingchart300/CONVERTOR-APP"
    "/releases/latest"
)
EXE_NAME = "CONVERTOR-APP.exe"
# Temporary staged download: same folder as the .exe (so the swap
# is a move on the same drive), but deliberately NOT an .exe —
# no second .exe may ever sit next to the real one.
STAGED_SUFFIX = ".update"
HELPER_SUFFIX = "-update-helper.bat"

API_TIMEOUT = 10
DOWNLOAD_TIMEOUT = 120
CHUNK_SIZE = 1024 * 1024  # 1 MB


def is_frozen() -> bool:
    """True only when run as a PyInstaller .exe."""
    return bool(getattr(sys, "frozen", False))


def exe_path() -> Path | None:
    """Path of the running .exe when frozen, else None."""
    if not is_frozen():
        return None
    return Path(sys.executable)


def staged_path(exe: Path | None = None) -> Path | None:
    """Path of our temporary staged download for ``exe``."""
    target = Path(exe) if exe is not None else exe_path()
    if target is None:
        return None
    return target.with_name(target.name + STAGED_SUFFIX)


def helper_path(exe: Path | None = None) -> Path | None:
    """Path of the temporary swap-helper .bat for ``exe``."""
    target = Path(exe) if exe is not None else exe_path()
    if target is None:
        return None
    return target.with_name(target.stem + HELPER_SUFFIX)


def _version_tuple(version: str | None) -> tuple[int, ...]:
    """``v0.8.2`` -> (0, 8, 2); unparseable -> () (never newer)."""
    if not version:
        return ()
    try:
        return tuple(int(part) for part in version.lstrip("v").split("."))
    except ValueError:
        return ()


def cleanup_staged(exe: Path | None = None) -> None:
    """Delete only our own staged temp file, if one is lying around."""
    staged = staged_path(exe)
    if staged is not None:
        try:
            staged.unlink(missing_ok=True)
        except OSError:
            pass


def check_exe_update(
    api_url: str | None = None, timeout: int = API_TIMEOUT
) -> dict:
    """Check GitHub Releases for a newer .exe. Never raises.

    ``api_url`` is only an injectable override for tests; the app
    always uses the real Releases API. Returns a dict like the
    git check in ``update_check.py``: status ``available`` /
    ``up_to_date`` / ``offline``, ``remote_version``,
    ``download_url`` (the .exe asset) and ``asset_size``.
    """
    url = api_url or RELEASES_API_URL
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "CONVERTOR-APP"}
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        tag = parse_version(str(data.get("tag_name") or ""))
        if not tag:
            raise ValueError("no tag_name in release")
        download_url = None
        asset_size = None
        for asset in data.get("assets") or []:
            if asset.get("name") == EXE_NAME:
                download_url = asset.get("browser_download_url")
                asset_size = asset.get("size")
                break
        if not download_url:
            raise ValueError("no CONVERTOR-APP.exe asset in release")
        local = local_version()
        if _version_tuple(tag) > _version_tuple(local):
            return {
                "status": "available",
                "local_version": local,
                "remote_version": tag,
                "download_url": download_url,
                "asset_size": asset_size,
                "message": "K dispozícii je aktualizácia.",
            }
        return {
            "status": "up_to_date",
            "local_version": local,
            "remote_version": tag,
            "download_url": None,
            "asset_size": asset_size,
            "message": "Máš najnovšiu verziu.",
        }
    except Exception:
        return {
            "status": "offline",
            "local_version": local_version(),
            "remote_version": None,
            "download_url": None,
            "asset_size": None,
            "message": "Kontrola sa nepodarila (offline alebo chyba siete).",
        }


def download_exe_update(
    download_url: str,
    expected_size: int | None = None,
    exe: Path | None = None,
    progress_callback=None,
) -> dict:
    """Download the new .exe to our temp file. Never raises.

    Streams the asset to ``CONVERTOR-APP.update`` next to the .exe
    (same folder = same drive, so the later swap is a move). If the
    download fails or the size does not match ``expected_size``,
    the temp file is deleted and the old .exe stays untouched.
    """
    target = Path(exe) if exe is not None else exe_path()
    staged = staged_path(target)
    if target is None or staged is None:
        return {"success": False, "message": "Nie je .exe verzia."}
    try:
        cleanup_staged(target)
        request = urllib.request.Request(
            download_url, headers={"User-Agent": "CONVERTOR-APP"}
        )
        downloaded = 0
        with urllib.request.urlopen(
            request, timeout=DOWNLOAD_TIMEOUT
        ) as response, staged.open("wb") as out:
            while True:
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if progress_callback is not None and expected_size:
                    progress_callback(
                        min(100, int(downloaded * 100 / expected_size))
                    )
        if expected_size and downloaded != expected_size:
            cleanup_staged(target)
            return {
                "success": False,
                "message": (
                    "Stiahnutý súbor nemá správnu veľkosť "
                    "— aktualizácia sa nespustí."
                ),
            }
        return {
            "success": True,
            "message": "Aktualizácia stiahnutá.",
            "staged_path": str(staged),
            "size": downloaded,
        }
    except Exception as exc:
        cleanup_staged(target)
        return {
            "success": False,
            "message": f"Sťahovanie aktualizácie zlyhalo: {exc.__class__.__name__}.",
        }


def build_swap_script(exe: Path, staged: Path, pid: int) -> str:
    """Text of the helper .bat that swaps the .exe after we quit.

    Waits until our process (``pid``) has exited, moves the staged
    file OVER the original .exe (same folder, same filename),
    starts the new .exe, and deletes the helper itself. It deletes
    nothing else — no settings, no user files, no other .exe.
    """
    exe = Path(exe)
    staged = Path(staged)
    lines = [
        "@echo off",
        f'set "EXE={exe}"',
        f'set "STAGED={staged}"',
        f'set "PID={int(pid)}"',
        ":wait",
        'tasklist /FI "PID eq %PID%" 2>nul | find /I "%PID%" >nul',
        "if not errorlevel 1 (",
        "  timeout /t 1 /nobreak >nul",
        "  goto wait",
        ")",
        'move /Y "%STAGED%" "%EXE%" >nul',
        'if exist "%EXE%" start "" "%EXE%"',
        'if exist "%STAGED%" del /F /Q "%STAGED%" >nul 2>&1',
        '(goto) 2>nul & del "%~f0"',
    ]
    return "\r\n".join(lines) + "\r\n"


def schedule_exe_restart(
    exe: Path | None = None,
    staged: Path | None = None,
    pid: int | None = None,
) -> bool:
    """Launch the swap helper and let it replace + restart the .exe.

    Returns True only if the helper was actually launched. Returns
    False — and launches nothing — when the paths cannot be
    resolved, the staged file is missing, or the launch fails.
    The caller must quit the app right after a True return, so the
    helper can move the file; the helper does the restart, so the
    caller must NOT also call ``spawn_restart()`` on this path.
    """
    target = Path(exe) if exe is not None else exe_path()
    staged_file = Path(staged) if staged is not None else staged_path(target)
    if target is None or staged_file is None or not staged_file.is_file():
        return False
    helper = helper_path(target)
    if helper is None:
        return False
    try:
        helper.write_text(
            build_swap_script(
                target, staged_file, pid if pid is not None else os.getpid()
            ),
            encoding="utf-8",
        )
    except OSError:
        return False
    try:
        kwargs: dict = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "stdin": subprocess.DEVNULL,
        }
        if os.name == "nt":
            kwargs["creationflags"] = (
                subprocess.DETACHED_PROCESS
                | subprocess.CREATE_NEW_PROCESS_GROUP
            )
            subprocess.Popen(["cmd", "/c", str(helper)], **kwargs)
        else:
            # No cmd.exe here (tests on Linux): do not pretend.
            helper.unlink(missing_ok=True)
            return False
        return True
    except Exception:
        try:
            helper.unlink(missing_ok=True)
        except OSError:
            pass
        return False
