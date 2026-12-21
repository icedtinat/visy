"""PyInstaller macOS app. Run via macos/build.py to prepare icons and licenses."""
import os
from pathlib import Path

root = Path(SPECPATH).parent
assets = Path(os.environ['VISY_BUILD_DIR'])
version = os.environ['VISY_BUILD_VERSION']
# Never copy the checkout wholesale. Runtime state, build tools, and tests stay out.
data = [(str(root / name), '.') for name in
        ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'config.example.json')]
data.extend((str(root / 'web' / name), 'web') for name in
            ('index.html', 'style.css', 'app.js', 'controls.js', 'effects.js', 'history.js', 'visy.png'))
data.append((str(root / 'licenses' / 'KUBAI-LICENSE.txt'), 'licenses'))
data.append((str(assets / 'licenses'), 'licenses/runtime'))

# The playwright.sync_api hook collects its JS driver and Node runtime.
analysis = Analysis([str(root / 'desktop.py')], pathex=[str(root)], datas=data,
                    hiddenimports=['playwright.sync_api', 'keyring.backends.macOS.api'],
                    excludes=['tkinter'])
archive = PYZ(analysis.pure)
program = EXE(archive, analysis.scripts, [], exclude_binaries=True,
              name='Visy', console=False, target_arch='arm64', upx=False,
              codesign_identity=None)
files = COLLECT(program, analysis.binaries, analysis.datas, name='Visy', upx=False)
bundle = BUNDLE(
    files,
    name='Visy.app',
    icon=str(assets / 'Visy.icns'),
    bundle_identifier='com.icedtinat.visy',
    version=version,
    info_plist={
        'CFBundleVersion': version,
        'LSMinimumSystemVersion': '14.0',
        'LSApplicationCategoryType': 'public.app-category.utilities',
        'NSHighResolutionCapable': True,
        'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
    },
)
