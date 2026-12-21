"""Desktop integrations shared by the local dashboard and both app launchers."""
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import subprocess
import sys


def private_directory(root: Path) -> Path:
    if sys.platform != 'win32':
        return root / '.private'
    # Never default to the working directory, the application bundle or a roaming profile.
    local = Path(os.environ.get('LOCALAPPDATA', ''))
    if not local.is_absolute():
        raise RuntimeError('Windows LocalAppData is unavailable.')
    return local / 'Visy'


def credentials_label() -> str:
    return 'Windows 凭据管理器' if sys.platform == 'win32' else '钥匙串'


class WindowsCredentials:
    """One local Windows Credential Manager entry for the active Visy account."""

    def __init__(self):
        from keyring.backends.Windows import WinVaultKeyring
        self._vault = WinVaultKeyring()
        self._vault.persist = 'local machine'

    @property
    def priority(self):
        return self._vault.priority

    def get_password(self, service, username):
        item = self._vault._read_credential(service)
        if item and item['UserName'] == username:
            return item.value
        return None

    def set_password(self, service, username, password):
        # keyring 25.7.0's multi-account set_password archives the previous secret
        # under a second target. A single CredWrite replaces only our own entry.
        self._vault._set_password(service, username, password)

    def delete_password(self, service, username):
        item = self._vault._read_credential(service)
        if item and item['UserName'] == username:
            self._vault._delete_password(service)


def chrome_path() -> Path | None:
    if sys.platform == 'win32':
        for name in ('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
            base = Path(os.environ.get(name, ''))
            if base.is_absolute():
                chrome = base / 'Google' / 'Chrome' / 'Application' / 'chrome.exe'
                if chrome.is_file():
                    return chrome
    elif sys.platform == 'darwin':
        chrome = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
        if chrome.is_file():
            return chrome
    return None


def lock_file(path: Path):
    """Return the open handle holding an exclusive lock until close, or fail immediately."""
    lock = path.open('a+b')
    try:
        if sys.platform == 'win32':
            import msvcrt
            # Lock a fixed range, including on an empty file. Windows permits locking past EOF.
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise BlockingIOError('Visy already running') from error
                raise
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        lock.close()
        raise
    return lock


@contextmanager
def keep_awake():
    """Inhibit automatic system sleep only for the lifetime of this worker thread."""
    if sys.platform == 'win32':
        import ctypes
        continuous, system_required = 0x80000000, 0x00000001
        request = ctypes.windll.kernel32.SetThreadExecutionState
        request.argtypes = [ctypes.c_uint32]
        request.restype = ctypes.c_uint32
        previous = request(continuous | system_required)
        try:
            yield
        finally:
            if previous:
                request(previous | continuous)
    elif sys.platform == 'darwin':
        with subprocess.Popen(['/usr/bin/caffeinate', '-i'], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as process:
            try:
                yield
            finally:
                process.terminate()
    else:
        yield
