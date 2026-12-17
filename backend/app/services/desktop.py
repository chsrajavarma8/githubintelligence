"""Operating-system notifications (Windows toast, Linux notify-send), so important events are seen with the tab closed.

Title and text are passed through environment variables, never interpolated into a command line, so repository or
issue text cannot inject shell or PowerShell code. Sending never blocks or fails the caller.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading

log = logging.getLogger("ghi.desktop")

APP_ID = "GitHub Intelligence"

# Uses the Windows Runtime toast API that ships with Windows 10/11; no module install needed.
_PS_TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$t = [Security.SecurityElement]::Escape($env:GHI_TOAST_TITLE)
$b = [Security.SecurityElement]::Escape($env:GHI_TOAST_BODY)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>")
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show(
    [Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def supported() -> dict[str, object]:
    if sys.platform == "win32":
        return {"supported": True, "method": "Windows toast notification"}
    if sys.platform.startswith("linux"):
        ok = shutil.which("notify-send") is not None
        return {"supported": ok, "method": "notify-send" if ok else None,
                "hint": None if ok else "Install libnotify: sudo apt install libnotify-bin (Debian/Ubuntu) or "
                                        "sudo dnf install libnotify (Fedora)."}
    return {"supported": False, "method": None, "hint": "Desktop notifications support Windows and Linux."}


def _run(title: str, body: str) -> None:
    env = {**os.environ, "GHI_TOAST_TITLE": title[:120], "GHI_TOAST_BODY": body[:300]}
    try:
        if sys.platform == "win32":
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                            _PS_TOAST], env=env, timeout=20, capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif sys.platform.startswith("linux") and shutil.which("notify-send"):
            # "--" ends option parsing, so text starting with "-" is not read as a flag.
            subprocess.run(["notify-send", "--app-name", APP_ID, "--", title[:120], body[:300]], env=env,
                           timeout=20, capture_output=True)
    except (OSError, subprocess.SubprocessError) as e:
        log.info("Desktop notification not shown: %s", type(e).__name__)


def send(title: str, body: str = "", *, wait: bool = False) -> None:
    if os.getenv("GHI_DISABLE_DESKTOP"):  # tests and headless servers
        return
    t = threading.Thread(target=_run, args=(title, body), daemon=True)
    t.start()
    if wait:
        t.join(25)
