"""Thread-safe emergency stop controller with optional Windows global hotkey (F8)."""

from __future__ import annotations

import contextlib
import ctypes
import logging
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes

logger = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
VK_F8 = 0x77
HOTKEY_ID = 0x494F  # 'IO'


class EmergencyStopController:
    """Manages emergency stop state and optional Win32 RegisterHotKey listener."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._triggered = False
        self._reason = ""
        self._listeners: list[Callable[[str], None]] = []
        self._hotkey_thread: threading.Thread | None = None
        self._hotkey_thread_id: int | None = None
        self._hotkey_registered = False
        self._hotkey_status_msg = "Atalho global não registrado."

    @property
    def is_triggered(self) -> bool:
        with self._lock:
            return self._triggered

    @property
    def reason(self) -> str:
        with self._lock:
            return self._reason

    @property
    def hotkey_registered(self) -> bool:
        return self._hotkey_registered

    @property
    def hotkey_status_message(self) -> str:
        return self._hotkey_status_msg

    def register_listener(self, fn: Callable[[str], None]) -> None:
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def trigger(self, reason: str = "Parada de emergência acionada.") -> None:
        with self._lock:
            self._triggered = True
            self._reason = reason
            listeners = list(self._listeners)
        logger.warning("PARADA DE EMERGÊNCIA: %s", reason)
        for fn in listeners:
            with contextlib.suppress(Exception):
                fn(reason)

    def reset(self) -> None:
        with self._lock:
            self._triggered = False
            self._reason = ""

    def start_global_hotkey(self, vk_code: int = VK_F8, label: str = "F8") -> bool:
        """Register a Win32 global hotkey on a lightweight background message loop."""
        if sys.platform != "win32":
            self._hotkey_status_msg = "Atalho global disponível apenas no Windows."
            return False
        if self._hotkey_thread is not None and self._hotkey_thread.is_alive():
            return self._hotkey_registered

        ready = threading.Event()
        result_box = [False]

        def _loop() -> None:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            self._hotkey_thread_id = int(kernel32.GetCurrentThreadId())
            ok = bool(user32.RegisterHotKey(None, HOTKEY_ID, 0, vk_code))
            result_box[0] = ok
            self._hotkey_registered = ok
            if ok:
                self._hotkey_status_msg = f"Tecla de emergência global '{label}' ativa."
            else:
                self._hotkey_status_msg = (
                    f"Não foi possível registrar '{label}' (conflito ou bloqueio do sistema); "
                    "use o botão Parar."
                )
            ready.set()
            if not ok:
                return

            msg = wintypes.MSG()
            try:
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                        self.trigger(f"Parada de emergência acionada via tecla global {label}.")
            finally:
                with contextlib.suppress(Exception):
                    user32.UnregisterHotKey(None, HOTKEY_ID)
                self._hotkey_registered = False

        self._hotkey_thread = threading.Thread(
            target=_loop, name="isekai-emergency-hotkey", daemon=True
        )
        self._hotkey_thread.start()
        ready.wait(timeout=1.5)
        return result_box[0]

    def stop_global_hotkey(self) -> None:
        if sys.platform == "win32" and self._hotkey_thread_id is not None:
            with contextlib.suppress(Exception):
                ctypes.windll.user32.PostThreadMessageW(self._hotkey_thread_id, WM_QUIT, 0, 0)
        if self._hotkey_thread is not None and self._hotkey_thread.is_alive():
            self._hotkey_thread.join(timeout=1.0)
        self._hotkey_thread = None
        self._hotkey_thread_id = None
        self._hotkey_registered = False
