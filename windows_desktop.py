"""Visy for Windows. Run the local dashboard in its own Chrome app window."""
import ctypes
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

import app
import helper
from system_support import chrome_path, lock_file


def alert(zh, en):
    import locale
    lang = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), 'en')
    ctypes.windll.user32.MessageBoxW(None, zh if lang.startswith('zh') else en, 'Visy', 0x30)


def launch_window(chrome, origin):
    # Chrome must not forward the window to the user's regular browsing session.
    return subprocess.Popen([
        str(chrome), f'--user-data-dir={helper.PRIVATE / "Dashboard"}',
        '--no-first-run', '--no-default-browser-check', '--disable-background-mode',
        '--disable-sync', '--disable-extensions', '--window-size=1250,900', f'--app={origin}/',
    ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def window_titles(process):
    """List only top-level windows of our Chrome profile, including minimized ones."""
    from ctypes import wintypes
    user = ctypes.windll.user32
    windows = {}
    if process.poll() is not None:
        return windows

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def collect(hwnd, _):
        owner = wintypes.DWORD()
        handle = wintypes.HWND(hwnd)
        user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value == process.pid and user.IsWindowVisible(handle):
            title = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(handle, title, len(title))
            windows[hwnd] = title.value
        return True

    user.EnumWindows(collect, 0)
    return windows


def dashboard_handle(process):
    # The page can finish loading just before Chrome displays its window.
    for _ in range(50):
        for hwnd, title in window_titles(process).items():
            if 'Visy' in title:
                return hwnd
        if process.poll() is not None:
            break
        time.sleep(.1)
    raise RuntimeError('No Visy window found.')


def close_window(process):
    from ctypes import wintypes
    for hwnd in window_titles(process):
        ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)  # WM_CLOSE


class WindowController(app.Controller):
    def __init__(self):
        super().__init__()
        self.ready = threading.Event()

    def snapshot(self):
        # Defer recovery until the dashboard can show its status. Never start a
        # background appointment job if Chrome could not open the app window.
        with self.lock:
            if not self.ready.is_set() and not self.closing:
                self.restore()
                self.ready.set()
            return super().snapshot()


def run_window(chrome, *, check=False):
    controller = WindowController()
    with app.local_server(controller) as server:
        service = threading.Thread(target=server.serve_forever, args=(.15,), daemon=True)
        service.start()
        done = threading.Event()
        process = None
        try:
            process = launch_window(chrome, controller.origin)
            for _ in range(150):
                if controller.ready.wait(.2):
                    break
                if process.poll() is not None:
                    raise RuntimeError('The dashboard window closed at startup.')
            else:
                raise RuntimeError('The dashboard did not load.')
            dashboard = dashboard_handle(process)
            if not check:
                threading.Thread(target=controller.watchdog, args=(done,), daemon=True).start()
                # The official statement may be open in a second Chrome window.
                # Its lifetime must not keep an invisible monitor running.
                while service.is_alive() and dashboard in window_titles(process):
                    service.join(.25)
        finally:
            done.set()
            if controller.ready.is_set():
                controller.request_exit()
                controller.wait_for_exit()
            server.shutdown()
            service.join()
            if process is not None and process.poll() is None:
                close_window(process)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    if check:
                        raise RuntimeError('Chrome did not close after the window test.') from None


def smoke_test(chrome):
    """Check the installed app against an empty user profile without an appointment account."""
    from playwright.sync_api import sync_playwright
    if not (app.ROOT / 'config.example.json').is_file() or helper.keychain().priority <= 0:
        raise RuntimeError('Missing runtime support.')
    with tempfile.TemporaryDirectory(prefix='Visy-test-') as temp:
        helper.PRIVATE = Path(temp)
        with lock_file(helper.PRIVATE / 'app.lock'):
            run_window(chrome, check=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=str(chrome), headless=True, chromium_sandbox=True)
            browser.close()


def main():
    if sys.platform != 'win32':
        raise SystemExit('This launcher requires Windows.')
    chrome = chrome_path()
    if '--smoke-test' in sys.argv:
        try:
            if not chrome:
                raise RuntimeError('Chrome missing.')
            smoke_test(chrome)
        except Exception:
            if sys.stderr:
                import traceback
                traceback.print_exc()
            return 1
        return 0
    if not chrome:
        alert('请安装 Google Chrome 后再打开 Visy。', 'Install Google Chrome, then reopen Visy.')
        return 1
    try:
        helper.ensure_private()
        with lock_file(helper.PRIVATE / 'app.lock'):
            run_window(chrome)
    except BlockingIOError:
        alert('Visy 已在运行，请切回已打开的窗口。', 'Visy is already open. Switch to its window.')
    except Exception:
        alert('无法启动 Visy。请检查本机文件夹权限，确认 Chrome 可以打开后重试。',
              'Visy could not start. Check local folder permissions and make sure Chrome can open.')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
