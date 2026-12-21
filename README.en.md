# Visy · U.S. Visa Interview Appointments in Canada

[简体中文](README.md) · English

Visy checks for U.S. B2 visa interview openings across Canada from your own computer. Book your first interview or look for an earlier date. Your operating system stores your password locally, so you can keep it private from booking agents. Visy is free for personal use.

> [!WARNING]
> **Disclaimer — Read before using Visy**
>
> Item 3 of the [Terms of Use](https://ais.usvisa-info.com/en-ca/niv/information/privacy_policy) for the U.S. visa appointment site in Canada prohibits automated access, including bots and scripts. Visy automates sign-in, appointment checks, booking and rescheduling. This restriction applies even if you use your own account on your own computer or only check for openings without booking.
>
> The site may suspend or terminate your account and report it to the relevant parties. The [official FAQ](https://ais.usvisa-info.com/en-ca/niv/information/faqs#covid_19_appt_avail_access_acct_limit) also warns that repeatedly refreshing a page over an extended period can lead to account deactivation.
>
> Visy is an unofficial tool and cannot guarantee a booking or an earlier date. **Before connecting your account, read the current terms, confirm whether you have permission to use Visy and decide whether to proceed.** Use Visy at your own risk. Without permission, check and book manually on the official site.

## Download Visy 0.4.0

| Direct download | Requirements | After downloading |
| --- | --- | --- |
| **[Download for Windows (ZIP)](https://github.com/icedtinat/visy/releases/download/v0.4.0/Visy-0.4.0-Windows-x64.zip)** | Windows 11 x64 | Extract all files and open `Visy.exe` |
| **[Download for Mac (DMG)](https://github.com/icedtinat/visy/releases/download/v0.4.0/Visy-0.4.0-macOS-arm64.dmg)** | Apple silicon, macOS 14 or later | Open the disk image and drag Visy into Applications |

Both versions require [Google Chrome](https://www.google.com/chrome/) and include Python. You can download them without signing in to GitHub.

[Release notes](https://github.com/icedtinat/visy/releases/tag/v0.4.0) · [SHA-256 checksums](https://github.com/icedtinat/visy/releases/download/v0.4.0/SHA256SUMS.txt) · [Run from source](#run-from-source)

## Installation

### Windows

1. Install Chrome. Right-click the downloaded ZIP and select **Extract All**.
2. Open the extracted `Visy` folder and double-click `Visy.exe`. Keep the `_internal` folder beside it. Use the same executable next time.
3. Visy opens in a separate Chrome app window. Minimize it to keep monitoring. Closing the main window stops checks.

### Mac

1. Choose **About This Mac** from the Apple menu to confirm you have an Apple silicon Mac. Install Chrome in **Applications**.
2. Open the downloaded DMG, drag **Visy** into **Applications**, then eject the disk image.
3. Launch **Visy** from **Applications**. When connecting your account, allow access to the corresponding login Keychain entry.

> The Windows app is unsigned. The Mac app has an ad hoc signature and has not been signed with an Apple Developer ID or notarized. If your system blocks the app, keep your security settings in place and [run from source](#run-from-source) or wait for a signed build.

To verify a download, run the command for your system in the download folder and compare the result with the matching entry in the checksum file above. Use `Get-FileHash .\Visy-0.4.0-Windows-x64.zip -Algorithm SHA256` in Windows PowerShell or `shasum -a 256 Visy-0.4.0-macOS-arm64.dmg` in macOS Terminal.

## Get Started in Three Steps

First, complete your application on the official site and check that you can select an interview date. **Connecting only checks your status. Starting auto-booking or authorizing rescheduling can submit a real request for everyone on your application.** Automated release tests use simulated applications. Live compatibility remains unverified. Follow the appointment site's rules. Availability depends on the consulate.

### 1. Connect Your Account

Select **Connect Account**, enter your appointment website email and password, then select **Connect & Check**. Visy finds your application automatically.

- **If the site asks for verification**, follow the prompts in the appointment window. After reading the statement, you may authorize Visy to check it on future sign-ins when the wording matches.
- **If several applications or none appear**, select **View Appointment Window**, open the application you want, check everyone listed, then return to Visy and select **Continue**. Future checks use this application.

### 2. Choose Interview Locations, Dates and a Check Interval

On **Home**, open **Interview Locations**. Choose one or more of Toronto, Vancouver, Ottawa, Montreal, Calgary, Halifax and Quebec City. Keep at least one selected. To book only in Vancouver, select Vancouver first, then deselect Toronto.

- **Flexible about location?** Visy checks your chosen locations in turn and prefers the earliest eligible day. If two locations have the same date, the one you selected first takes priority. Visy selects the earliest available time there and submits at most once per round.
- **A location is unavailable?** Visy skips locations the site does not offer for your application. If none are selectable, it pauses for review. The official site determines your options.
- **Rescheduling in another city?** Choose where you can attend the new interview. You can include your current location too. The review shows your original appointment separately from the locations you selected.

Choose the earliest and latest dates you can attend on the local calendar of the interview location. Both dates count. **Check Dates Through** controls how far ahead to look and can match the latest acceptable date. Choose checks every 5, 15, 30 or 60 minutes. A busy site can delay checks.

| Your situation | Next step |
| --- | --- |
| No appointment | Select **Start Auto-Booking**, review your account, consulate and dates, then start. Visy tries the earliest time on the earliest eligible day it finds. |
| Looking for an earlier date | Verify your current appointment and choose a range ending before that day. Select **Start Auto-Rescheduling**, then **Authorize & Start**. Visy uses the site's rescheduling process without first canceling your appointment. |
| Status unclear | Check the applicants, location and time on the website, then recheck in Visy. Submissions pause while the status is unclear. |

### 3. Keep Visy Running and Check the Result

Keep your computer awake and online with Visy and the appointment window open. You can minimize Visy. Several days may pass without a suitable opening. **Date History** shows dates Visy saw open, reopen or close over the last seven days. Select a day to see changes by hour and location. Check timestamps use Toronto time. Interview times are local to the consulate. Each location’s first check sets a baseline, so the history may be empty at first.

**After submission, confirm the outcome on the website.** If it's unclear, keep the local receipt and select **Verify Again**. Clear the duplicate-submission lock only after confirming on the website that this request failed.

## Pause, Quit and Reopen

- Select **Pause Monitoring** on Home to take a break. When you return, check the status and review your appointment and dates before starting again. Rescheduling needs fresh authorization.
- To exit, select **Quit App** and then **Stop & Quit**. Before connecting or after disconnecting, the quit button is in the footer. After connecting, you can also quit from **Settings**. On Mac, closing the window or pressing ⌘Q during checks asks for confirmation. On Windows, closing the app window also stops monitoring. Chrome may close without prompting. Sleep, shutdown and quitting interrupt checks.
- After an unexpected interruption, a first-booking search may resume when you reopen Visy. Check Home before starting a task. Never run the desktop and source versions on the same application at the same time.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Appointment window missing | Check that Chrome is installed, your system credential store is available and you are online. Select **View Appointment Window** to look for verification prompts. |
| Password changed | Stop checks, then use **Settings → Update Account** to enter the new password. |
| Windows reports a missing file | Extract the entire ZIP again and keep the `_internal` folder next to `Visy.exe`. |

## Where Your Data Goes

- **Passwords** are stored locally in Windows Credential Manager or macOS Keychain. Your local browser submits credentials to `ais.usvisa-info.com` to sign in or renew a session. Visy has no cloud service that receives your account or password.
- **Email, application ID, settings, logs, date history and receipts** are shared between Windows builds under `%LOCALAPPDATA%\Visy\`. The Mac app stores them in `~/Library/Application Support/Visy/`. The Mac source version uses the project's `.private/` folder separately. Some files are readable as plain text. Keep these folders, used project directories and exported CSV files private and out of cloud sync.
- **To switch applications**, stop checks and select **Settings → Disconnect Account** before reconnecting. This removes the corresponding saved password, account settings, activity logs and date history. Visy retains receipts to prevent duplicate submissions. If there's a receipt, reconnect the original account and application to verify it.

## Run From Source

Desktop users can skip this section. Download the [Visy 0.4.0 source code](https://github.com/icedtinat/visy/archive/refs/tags/v0.4.0.zip). Extract it into a private folder with cloud sync turned off.

**Windows** users need Chrome and 64-bit Python 3.13 with the `py` launcher. Double-click `windows\Start Visy.cmd`. The first launch creates a virtual environment and downloads dependencies. Keep the command window open. Quit from inside Visy before closing it. To build the portable app, see [build instructions](docs/HANDOFF.md#build-the-windows-app).

**Mac** users need Python 3.13. Open Terminal, type `cd` followed by a space, drag the folder containing `app.py` into Terminal and press Return. Run these two commands once.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

The source version prefers Chrome. If you don't have Chrome, run `.venv/bin/python -m playwright install chromium` once. Launch Visy from the project folder each time with this command.

```sh
.venv/bin/python app.py --open
```

Keep Terminal and the appointment window open. If the dashboard doesn't open, copy the full local address from Terminal, including the port number. Closing the dashboard tab may leave monitoring active. Use **Quit App** to stop it.

## License

Use Visy only for your own account and appointment. Commercial use, resale and redistribution are prohibited. You may not monitor or book for others, even for free. See the [project license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).
