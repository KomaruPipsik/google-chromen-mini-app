import base64
import ctypes
import os
import subprocess
import threading
import time
import webbrowser
import winsound

import cv2
import numpy as np
import pyautogui
import requests
from PIL import ImageGrab

# ВПИШИ СЮДА СВОЙ HTTPS АДРЕС СЕРВЕРА (БЕЗ / НА КОНЦЕ)
SERVER_URL = os.getenv("CHROMEN_SERVER_URL", "https://YOUR-SERVER-URL.up.railway.app").rstrip("/")
PC_LABEL = os.getenv("CHROMEN_PC_LABEL", os.environ.get("COMPUTERNAME", "PC"))

keep_awake = False
stream_active = False
stream_fps = 2.0
stream_width = 1280


def capture_jpeg_b64(max_width: int = 1280, quality: int = 60) -> str:
    img = ImageGrab.grab(all_screens=True)
    if max_width > 0 and img.width > max_width:
        ratio = max_width / float(img.width)
        img = img.resize((max_width, max(1, int(img.height * ratio))))
    frame = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), max(15, min(90, quality))])
    if not ok:
        return ""
    return base64.b64encode(buf.tobytes()).decode("ascii")


def set_volume(level: int) -> bool:
    level = max(0, min(100, int(level)))
    scalar = level / 100.0
    try:
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        devices = AudioUtilities.GetSpeakers()
        if hasattr(devices, "EndpointVolume") and devices.EndpointVolume is not None:
            devices.EndpointVolume.SetMasterVolumeLevelScalar(scalar, None)
            return True
        if hasattr(devices, "Activate"):
            iface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol = cast(iface, POINTER(IAudioEndpointVolume))
            vol.SetMasterVolumeLevelScalar(scalar, None)
            return True
    except Exception:
        pass
    return False


def speak_text(text: str) -> str:
    clean = (text or "").replace('"', "'").strip()
    if not clean:
        return "Пустой текст"
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f'$s.Speak("{clean}")'
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        check=False,
    )
    return f"Озвучено: {clean}"


def handle_command(cmd: dict) -> tuple[bool, str]:
    global keep_awake, stream_active, stream_fps, stream_width

    action = str(cmd.get("action") or "").strip().lower()
    params = cmd.get("params") or {}

    try:
        if action == "ping":
            return True, f"ПК «{PC_LABEL}» онлайн"

        if action == "snap_frame":
            w = int(params.get("width", stream_width) or 1280)
            q = int(params.get("quality", 65) or 65)
            b64 = capture_jpeg_b64(max_width=w, quality=q)
            if b64:
                requests.post(
                    f"{SERVER_URL}/agent/frame",
                    json={"pc_label": PC_LABEL, "jpeg_b64": b64},
                    timeout=10,
                )
            return True, "Кадр отправлен"

        if action == "stream_start":
            stream_fps = max(0.5, min(5.0, float(params.get("fps", 2.0) or 2.0)))
            stream_width = max(320, min(1920, int(params.get("width", 1280) or 1280)))
            stream_active = True
            return True, f"Поток запущен ({stream_fps} FPS)"

        if action == "stream_stop":
            stream_active = False
            return True, "Поток остановлен"

        if action == "keep_awake":
            keep_awake = not keep_awake
            return True, f"Анти-сон: {'ВКЛ' if keep_awake else 'ВЫКЛ'}"

        if action == "beep":
            winsound.Beep(1000, 500)
            return True, "Сигнал воспроизведён"

        if action == "siren":
            for _ in range(3):
                winsound.Beep(1450, 180)
                winsound.Beep(780, 180)
            return True, "Сирена воспроизведена"

        if action == "say":
            return True, speak_text(str(params.get("text") or ""))

        if action == "volume":
            val = int(params.get("value", 50))
            ok = set_volume(val)
            return ok, f"Громкость: {val}%" if ok else "Ошибка громкости"

        if action == "move":
            dx = int(params.get("dx", 0))
            dy = int(params.get("dy", 0))
            pyautogui.moveRel(dx, dy, duration=0.04)
            return True, f"Курсор ({dx}, {dy})"

        if action == "click":
            pyautogui.click()
            return True, "ЛКМ"

        if action == "right_click":
            pyautogui.rightClick()
            return True, "ПКМ"

        if action == "double_click":
            pyautogui.doubleClick()
            return True, "Двойной клик"

        if action == "type":
            txt = str(params.get("text") or "")
            if txt:
                pyautogui.write(txt, interval=0.02)
            return True, f"Напечатано: {txt}"

        if action in ("enter", "space", "esc"):
            pyautogui.press(action)
            return True, f"Нажато {action}"

        if action == "alt_tab":
            pyautogui.hotkey("alt", "tab")
            return True, "Alt+Tab"

        if action == "close_tab":
            pyautogui.hotkey("ctrl", "w")
            return True, "Закрыта вкладка"

        if action == "min_all":
            pyautogui.hotkey("win", "d")
            return True, "Окна свёрнуты"

        if action == "open_url":
            url = str(params.get("url") or "").strip()
            if url:
                if not url.startswith(("http://", "https://")):
                    url = "https://" + url
                webbrowser.open(url)
                return True, f"Открыто: {url}"
            return False, "Пустой URL"

        if action == "fake_error":
            title = str(params.get("title") or "Error")
            text = str(params.get("text") or "System Error")
            threading.Thread(
                target=lambda: ctypes.windll.user32.MessageBoxW(None, text, title, 0x10 | 0x1000),
                daemon=True,
            ).start()
            return True, "Окно ошибки показано"

        if action == "lock":
            ctypes.windll.user32.LockWorkStation()
            return True, "ПК заблокирован"

        return False, f"Неизвестная команда: {action}"
    except Exception as e:
        return False, f"Ошибка: {e}"


def stream_worker():
    while True:
        if stream_active:
            try:
                b64 = capture_jpeg_b64(max_width=stream_width, quality=55)
                if b64:
                    requests.post(
                        f"{SERVER_URL}/agent/frame",
                        json={"pc_label": PC_LABEL, "jpeg_b64": b64},
                        timeout=8,
                    )
            except Exception:
                pass
            time.sleep(max(0.2, 1.0 / stream_fps))
        else:
            time.sleep(0.3)


def awake_worker():
    while True:
        time.sleep(120)
        if keep_awake:
            try:
                pyautogui.moveRel(1, 0, duration=0.05)
                pyautogui.moveRel(-1, 0, duration=0.05)
            except Exception:
                pass


def main():
    threading.Thread(target=stream_worker, daemon=True).start()
    threading.Thread(target=awake_worker, daemon=True).start()

    while True:
        try:
            resp = requests.post(
                f"{SERVER_URL}/agent/poll",
                json={"pc_label": PC_LABEL},
                timeout=10,
            )
            if resp.status_code == 200:
                data = resp.json()
                for cmd in data.get("commands", []):
                    ok, msg = handle_command(cmd)
                    try:
                        requests.post(
                            f"{SERVER_URL}/agent/result",
                            json={
                                "cmd_id": cmd.get("id"),
                                "ok": ok,
                                "message": msg,
                                "pc_label": PC_LABEL,
                            },
                            timeout=8,
                        )
                    except Exception:
                        pass
            time.sleep(0.4)
        except Exception:
            time.sleep(2.0)


if __name__ == "__main__":
    main()
