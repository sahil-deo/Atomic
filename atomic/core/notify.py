"""Desktop notifications: shown by an open page that is allowed to, else with the OS's own mechanism."""
from __future__ import annotations

import asyncio
import shutil
import sys
import uuid


# What the operating system plays when no open page can: macOS sound names for our choices.
MAC_SOUNDS = {"default": "Glass", "chime": "Glass", "ping": "Ping", "pop": "Pop"}


def _command(title: str, text: str, sound: str = "default") -> list[str] | None:
    if sys.platform == "darwin" and shutil.which("osascript"):
        q = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
        named = f' sound name "{MAC_SOUNDS[sound]}"' if sound in MAC_SOUNDS else ""
        return ["osascript", "-e", f'display notification "{q(text)}" with title "{q(title)}"{named}']
    if sys.platform.startswith("linux") and shutil.which("notify-send"):
        quiet = ["--hint=int:suppress-sound:1"] if sound == "none" else []
        return ["notify-send", "--app-name=Atomic", *quiet, title, text]
    if sys.platform == "win32" and shutil.which("powershell"):
        q = lambda s: s.replace("'", "''")
        script = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
                  "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
                  f"$x = $t.GetElementsByTagName('text'); $x.Item(0).AppendChild($t.CreateTextNode('{q(title)}')) > $null;"
                  f"$x.Item(1).AppendChild($t.CreateTextNode('{q(text)}')) > $null;"
                  "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Atomic').Show([Windows.UI.Notifications.ToastNotification]::new($t))")
        return ["powershell", "-NoProfile", "-Command", script]
    return None


async def send_notification(title: str, text: str, sound: str = "default") -> bool:
    cmd = _command(title, text, sound)
    if not cmd:
        return False
    try:
        p = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(p.wait(), 10)
        return p.returncode == 0
    except Exception:
        return False


async def notify_owner(bus, title: str, text: str, *, app: str | None = None, conversation: str | None = None,
                       always: bool = False) -> bool:
    """One desktop notification. A click on the browser's one opens the conversation or the app.
    always: something is waiting on the owner, so their notification choices do not hide it."""
    if not always and bus.level(app) != "all":
        return False
    if bus.desktop_subs:
        bus.publish("desktop", id=uuid.uuid4().hex[:8], title=title, text=text, app=app, conversation=conversation, sound=bus.sound())
        return True
    return await send_notification(title, text, bus.sound())
