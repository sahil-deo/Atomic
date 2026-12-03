"""Desktop notifications: shown by an open page that is allowed to, else with the OS's own mechanism."""
from __future__ import annotations

import asyncio
import shutil
import sys
import uuid


def _command(title: str, text: str) -> list[str] | None:
    if sys.platform == "darwin" and shutil.which("osascript"):
        q = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
        return ["osascript", "-e", f'display notification "{q(text)}" with title "{q(title)}" sound name "Glass"']
    if sys.platform.startswith("linux") and shutil.which("notify-send"):
        return ["notify-send", "--app-name=Atomic", title, text]
    if sys.platform == "win32" and shutil.which("powershell"):
        q = lambda s: s.replace("'", "''")
        script = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
                  "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
                  f"$x = $t.GetElementsByTagName('text'); $x.Item(0).AppendChild($t.CreateTextNode('{q(title)}')) > $null;"
                  f"$x.Item(1).AppendChild($t.CreateTextNode('{q(text)}')) > $null;"
                  "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Atomic').Show([Windows.UI.Notifications.ToastNotification]::new($t))")
        return ["powershell", "-NoProfile", "-Command", script]
    return None


async def send_notification(title: str, text: str) -> bool:
    cmd = _command(title, text)
    if not cmd:
        return False
    try:
        p = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(p.wait(), 10)
        return p.returncode == 0
    except Exception:
        return False


async def notify_owner(bus, title: str, text: str, *, app: str | None = None, conversation: str | None = None) -> bool:
    """One desktop notification. A click on the browser's one opens the conversation or the app."""
    if bus.desktop_subs:
        bus.publish("desktop", id=uuid.uuid4().hex[:8], title=title, text=text, app=app, conversation=conversation)
        return True
    return await send_notification(title, text)
