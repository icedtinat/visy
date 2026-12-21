"""Build, check and package the Windows x64 application from a clean Python 3.13 venv."""
from hashlib import file_digest
from importlib.metadata import distribution
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'output'
VERSION = (ROOT / 'VERSION').read_text(encoding='ascii').strip()
ARCHIVE = f'Visy-{VERSION}-Windows-x64.zip'
WEB = ('index.html', 'style.css', 'app.js', 'controls.js', 'effects.js', 'history.js', 'visy.png')


def notices(app):
    for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'README.md', 'README.en.md', 'VERSION'):
        shutil.copyfile(ROOT / name, app / name)
    (app / 'docs').mkdir(exist_ok=True)
    shutil.copyfile(ROOT / 'docs' / 'HANDOFF.md', app / 'docs' / 'HANDOFF.md')
    target = app / 'licenses' / 'runtime'
    target.mkdir(parents=True)
    shutil.copyfile(ROOT / 'licenses' / 'KUBAI-LICENSE.txt', target.parent / 'KUBAI-LICENSE.txt')
    source = Path(sys.base_prefix) / 'LICENSE.txt'
    if not source.is_file():
        source = Path(sysconfig.get_path('stdlib')) / 'LICENSE.txt'
    shutil.copyfile(source, target / 'Python.txt')
    for name in ('playwright', 'greenlet', 'keyring', 'pywin32-ctypes', 'tzdata', 'jaraco.classes',
                 'jaraco.context', 'jaraco.functools', 'more-itertools', 'packaging', 'setuptools',
                 'pyinstaller'):
        dist = distribution(name)
        files = [f for f in dist.files if f.parts[0].endswith('.dist-info')
                 and f.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE'))]
        if not files:
            raise RuntimeError(f'Missing license for {name}')
        for f in files:
            shutil.copyfile(dist.locate_file(f), target / f'{name}-{dist.version}-{f.name}')


def verify(app):
    internal = app / '_internal'
    for name in ['config.example.json', 'tzdata/zoneinfo/America/Toronto', 'playwright/driver/node.exe',
                 'playwright/driver/LICENSE', 'playwright/driver/package/cli.js',
                 'playwright/driver/package/ThirdPartyNotices.txt', *('web/' + f for f in WEB)]:
        if not (internal / name).is_file():
            raise RuntimeError(f'Missing resource: {name}')
    for path in app.rglob('*'):
        if path.is_symlink() or path.name.lower() in {
            '.private', '.env', 'storage-state.json', 'config.json', 'submission.json', 'server.json'
        } or path.suffix.lower() in {'.sqlite', '.db', '.jsonl', '.log'}:
            raise RuntimeError(f'Unexpected file in bundle: {path.name}')


def main():
    if sys.platform != 'win32' or sysconfig.get_platform() != 'win-amd64' or sys.version_info[:2] != (3, 13):
        raise SystemExit('Build on Windows with x64 CPython 3.13.')
    OUTPUT.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='win-', dir=OUTPUT) as folder:
        work = Path(folder)
        # Only add public application assets. The Playwright hook packages Node and the JS driver.
        data = [f'--add-data={ROOT / "config.example.json"}:.',
                *(f'--add-data={ROOT / "web" / f}:web' for f in WEB)]
        subprocess.run([
            sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed', '--noupx',
            '--name', 'Visy', '--icon', ROOT / 'web' / 'visy.png', '--specpath', work, '--workpath', work / 'build',
            '--distpath', work / 'dist', '--hidden-import=keyring.backends.Windows',
            '--collect-submodules=win32ctypes.core.ctypes', '--hidden-import=playwright.sync_api',
            '--hidden-import=tzdata', '--exclude-module=tkinter', '--exclude-module=cffi',
            *data, ROOT / 'windows_desktop.py'
        ], cwd=ROOT, check=True, env=dict(os.environ, PYINSTALLER_CONFIG_DIR=str(work / 'cache')))
        app = work / 'dist' / 'Visy'
        notices(app)
        verify(app)
        archive = work / ARCHIVE
        shutil.make_archive(str(archive.with_suffix('')), 'zip', app.parent, 'Visy')
        # Verify the exact download after extracting it to a fresh location.
        check_dir = work / 'extracted'
        with ZipFile(archive) as package:
            package.extractall(check_dir)
        extracted = check_dir / 'Visy'
        subprocess.run([extracted / 'Visy.exe', '--smoke-test'], cwd=extracted, check=True, timeout=90)
        result = archive.replace(OUTPUT / ARCHIVE)
        with result.open('rb') as stream:
            digest = file_digest(stream, 'sha256').hexdigest()
        (OUTPUT / (ARCHIVE + '.sha256')).write_text(f'{digest}  {ARCHIVE}\n', encoding='ascii', newline='\n')
        print(result, digest)


if __name__ == '__main__':
    main()
