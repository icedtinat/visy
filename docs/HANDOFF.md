# Development and Verification

Visy checks U.S. B2 interview appointments at selected locations in Canada on Windows and macOS. See the [Chinese](../README.md) or [English](../README.en.md) guide for installation and use.

## Windows

Run `windows_desktop.py` with Python 3.13 x64, or use `windows\Start Visy.cmd` to install the requirements and launch. The dashboard uses its own Chrome app window. The appointment worker opens a separate temporary browser context. Source and packaged launches share a per-user lock and data in `%LOCALAPPDATA%\Visy`. Never copy a used dashboard profile into a release. Windows stores the current account password in one local Credential Manager entry. The adapter depends on the pinned keyring Windows backend. Run credential replacement tests before changing its version.

## Mac Entry Points

| | Desktop app | Source dashboard |
| --- | --- | --- |
| Launch | Open `Visy.app` from Applications. The entry point is `desktop.py`. | Run `.venv/bin/python app.py --open` from the project folder. |
| Interface | An independent Mac window | The local address printed in Terminal |
| Runtime | Bundled Python and dependencies, with Chrome installed in Applications | Python 3.13, dependencies from `requirements.txt` and Chrome or Playwright Chromium |
| Local data | `~/Library/Application Support/Visy/` | The project's ignored `.private/` directory |

Both use the local dashboard and same-origin loopback API. `127.0.0.1:4173/prototype.html` is an old preview. Check the running app or source dashboard when reviewing changes.

The Mac desktop and source versions use separate Keychain entries and local data. Avoid running both against the same application. Each instance has its own submission records. Keep logs, observation databases, receipts, browser profiles, local paths, real IDs and credentials out of source control, packages and shared screenshots.

## Workflow

- Initial connection takes the appointment email and password. The official browser window handles verification. Automatic acknowledgment of matching sign-in text is optional.
- The first check is read-only. If a single application is identified, Visy binds it automatically. If there are several candidates or none, the user opens the intended application on the website and continues in Visy. Future checks reuse the same application. Switching requires disconnecting first.
- A verified unbooked application allows the user to select one or more interview locations, the interview window, observation cutoff and check interval. Starting auto-booking requires reviewing these settings.
- The ordered `cities` list contains only supported canonical names. A legacy single `city` is still valid. Map each location to a visible, enabled option for this application. A multi-location check compares days across locations, uses selection order to break ties and reloads the chosen location to verify before submitting. A new selection must never reuse another location’s address, date or time. Keep histories per city and combine only selected cities in reports.
- An existing appointment stops the first-booking flow. A separate one-use approval identifies the original visit. Keep the original location separate from approved destinations. Only earlier days qualify. The worker rechecks the visit before submitting and never cancels first. Approval stays in memory and expires when the task ends.
- An ambiguous result locks submissions. Confirm the outcome on the official site before resolving a failed request. Retained receipts must match the original account and application. After an interruption, a pending new receipt takes precedence over the archived original.
- The Mac versions use macOS Keychain. Windows uses Windows Credential Manager. The local browser sends credentials to the appointment website to sign in. The local data directory holds the email, discovered schedule ID, settings, logs, observation records and receipts. The dashboard uses browser storage for theme and language.

## Run Tests

Install the source dependencies and Google Chrome. From the project root, run

```sh
.venv/bin/python -B -m unittest discover -s tests
```

The suite uses temporary storage and isolated browser contexts. Desktop integration tests exercise the loopback API with a simulated appointment worker. Worker tests serve fixture pages and intercept external requests. Never use real credentials, a real Keychain entry or a live appointment session in tests. Local tests cannot establish live website compatibility.

## Build the Windows App

Use Windows 11 x64 with Chrome and Python 3.13 x64 installed. In a clean checkout, run these commands in PowerShell.

```powershell
py -3.13 -m venv .build-venv
.\.build-venv\Scripts\python.exe -m pip install --only-binary=:all: -r windows\requirements-build.txt
.\.build-venv\Scripts\python.exe -B -m unittest discover -s tests
.\.build-venv\Scripts\python.exe windows\build.py
```

The builder creates a portable `output\Visy-0.4.0-Windows-x64.zip` with the icon, Python runtime, web assets and licenses, plus a SHA-256 file. It extracts the archive and starts Visy against an empty temporary profile. The smoke test requires a working Chrome window and checks that the Playwright driver can start a separate browser. No sign-in is required. CI repeats these checks on a hosted Windows runner on manual dispatch or a push to the Windows preview branch. Use the portable ZIP inside the workflow artifact for a release. The executable has no publisher signature.

## Build the macOS App

Use a clean source checkout on an Apple silicon Mac with the Xcode Command Line Tools and Chrome installed. The preparation script downloads a pinned CPython archive, checks its SHA-256 and installs the build dependencies in `output/`. From the project root, run

```sh
sh macos/prepare.sh
output/build-runtime/bin/python macos/build.py
output/Visy.app/Contents/MacOS/Visy --smoke-test
(cd output && shasum -a 256 --check Visy-0.4.0-macOS-arm64.dmg.sha256)
```

The builder generates an app icon from `web/visy.png`, bundles the desktop runtime and local assets, checks the ad-hoc signature and produces a drag-to-install DMG. Test a copy from the mounted disk image before sharing. The smoke test uses temporary storage and does not open an appointment session.

## Before Sharing a Build

1. Verify the welcome screen, language and theme switching, account connection, first booking, rescheduling, pause, restart, receipt recovery, disconnection and quit using isolated fixtures. Check the app bundle separately from browser tests.
2. Export reviewed source with `git archive`. Exclude local data, environment files, caches, browser profiles and generated output. Inspect packaged files and include the personal-use license and third-party notices.
3. Build Windows and Mac packages from the same commit. Update `VERSION` and both download tables together. Check each SHA-256 against the build output, publish the ZIP, DMG and `SHA256SUMS.txt` under the matching tag, then verify both public downloads without a GitHub session. Document the Windows signing and macOS Developer ID and notarization status alongside the source instructions.
