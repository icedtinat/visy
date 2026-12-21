"""Create a local, ad-hoc signed Visy.app and a drag-to-install disk image."""
import argparse
import hashlib
import importlib.metadata
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import sysconfig
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'output'
VERSION = (ROOT / 'VERSION').read_text(encoding='ascii').strip()
DMG = f'Visy-{VERSION}-macOS-arm64.dmg'


def run(*args, **options):
    subprocess.run(args, cwd=ROOT, check=True, **options)


def make_icon(work):
    # Center the supplied logo on a transparent square, maintaining its aspect ratio.
    import AppKit as kit
    image = kit.NSImage.alloc().initWithContentsOfFile_(str(ROOT / 'web' / 'visy.png'))
    width, height = image.size()
    icons = work / 'Visy.iconset'
    icons.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            pixels = size * scale
            bitmap = kit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
                None, pixels, pixels, 8, 4, True, False, kit.NSDeviceRGBColorSpace, 0, 0)
            ratio = pixels / max(width, height)
            w, h = width * ratio, height * ratio
            kit.NSGraphicsContext.saveGraphicsState()
            try:
                ctx = kit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(bitmap)
                kit.NSGraphicsContext.setCurrentContext_(ctx)
                ctx.setImageInterpolation_(kit.NSImageInterpolationHigh)
                image.drawInRect_fromRect_operation_fraction_(
                    (((pixels-w)/2, (pixels-h)/2), (w, h)), kit.NSZeroRect, kit.NSCompositingOperationCopy, 1)
            finally:
                kit.NSGraphicsContext.restoreGraphicsState()
            name = f'icon_{size}x{size}' + ('@2x' if scale == 2 else '') + '.png'
            (icons / name).write_bytes(bytes(bitmap.representationUsingType_properties_(kit.NSBitmapImageFileTypePNG, {})))
    run('iconutil', '--convert', 'icns', '--output', work / 'Visy.icns', icons)


def licenses(work):
    destination = work / 'licenses'
    destination.mkdir()
    shutil.copyfile(Path(sysconfig.get_path('stdlib')) / 'LICENSE.txt', destination / 'Python.txt')
    notices = OUTPUT / 'python-source' / 'python' / 'licenses'
    if not (notices / 'LICENSE.cpython.txt').is_file():
        raise RuntimeError('Run sh macos/prepare.sh to install the pinned runtime and license files')
    for notice in notices.glob('LICENSE.*.txt'):
        shutil.copyfile(notice, destination / notice.name)
    for name in ('keyring', 'playwright', 'greenlet', 'pyobjc-framework-Cocoa',
                 'pyobjc-framework-WebKit', 'pyinstaller', 'jaraco.classes',
                 'jaraco.context', 'jaraco.functools', 'more-itertools', 'packaging', 'setuptools'):
        dist = importlib.metadata.distribution(name)
        files = [path for path in dist.files if path.parts[0].endswith('.dist-info')
                 and path.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE'))]
        if not files:
            raise RuntimeError(f'Missing license for {name}')
        for path in files:
            shutil.copyfile(dist.locate_file(path), destination / f'{name}-{dist.version}-{path.name}')


def verify(app):
    run('codesign', '--verify', '--deep', '--strict', '--verbose', app)
    framework = app / 'Contents' / 'Frameworks'
    for resource in ('web/index.html', 'config.example.json', 'licenses/runtime/Python.txt'):
        if not (framework / resource).is_file():
            raise RuntimeError(f'Missing app resource: {resource}')
    driver = framework / 'playwright' / 'driver'
    run(driver / 'node', driver / 'package' / 'cli.js', '--version')
    # Do not ship an advertised macOS 14 bundle that depends on newer libraries.
    native = [app / 'Contents/MacOS/Visy', driver / 'node']
    native += [p for p in framework.rglob('*') if not p.is_symlink() and p.suffix in ('.so', '.dylib')]
    headers = subprocess.check_output(['otool', '-arch', 'arm64', '-l', *native], text=True)
    for line in headers.splitlines():
        if line.strip().startswith('minos ') and tuple(map(int, line.split()[1].split('.')[:2])) > (14, 0):
            raise RuntimeError('A bundled library needs newer macOS. Rebuild with sh macos/prepare.sh')
    for path in app.rglob('*'):
        if path.name in ('.private', '.env', 'submission.json', 'config.json', 'storage-state.json'):
            raise RuntimeError(f'Unexpected state in bundle: {path.name}')
        if path.is_symlink() and not path.resolve(strict=True).is_relative_to(app):
            raise RuntimeError(f'External link in bundle: {path.name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app-only', action='store_true', help='Skip DMG creation for local testing')
    args = parser.parse_args()
    if sys.platform != 'darwin' or platform.machine() != 'arm64' or sys.version_info[:2] != (3, 13):
        parser.error('Use macOS on Apple Silicon with arm64 Python 3.13')
    OUTPUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='build-', dir=OUTPUT) as folder:
        work = Path(folder)
        make_icon(work)
        licenses(work)
        env = dict(os.environ, VISY_BUILD_DIR=folder, VISY_BUILD_VERSION=VERSION,
                   PYINSTALLER_CONFIG_DIR=str(work / 'cache'),
                   PYINSTALLER_STRICT_BUNDLE_CODESIGN_ERROR='1')
        run(sys.executable, '-m', 'PyInstaller', '--log-level', 'WARN',
            '--workpath', work / 'build', '--distpath', work / 'dist', ROOT / 'macos' / 'Visy.spec', env=env)
        stage = work / 'disk'
        stage.mkdir()
        app = (work / 'dist' / 'Visy.app').rename(stage / 'Visy.app')
        verify(app)
        if not args.app_only:
            (stage / 'Applications').symlink_to('/Applications', target_is_directory=True)
            run('hdiutil', 'create', '-volname', 'Visy', '-srcfolder', stage, '-fs', 'HFS+',
                '-format', 'UDZO', work / DMG)
            run('hdiutil', 'verify', work / DMG)
            dmg = (work / DMG).replace(OUTPUT / DMG)
            with dmg.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            (OUTPUT / (DMG + '.sha256')).write_text(f'{digest}  {DMG}\n')
            print(dmg, digest)
        previous = OUTPUT / 'Visy.app'
        if previous.exists():
            with (previous / 'Contents/Info.plist').open('rb') as stream:
                if previous.is_symlink() or plistlib.load(stream).get('CFBundleIdentifier') != 'com.icedtinat.visy':
                    raise RuntimeError('The output directory already contains another application')
            previous.rename(work / 'old.app')
        print(app.rename(previous))


if __name__ == '__main__':
    main()
