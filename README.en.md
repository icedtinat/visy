# Visy · U.S. Visa Interview Appointments in Canada

[简体中文](README.md) · English

Visy checks for **U.S. B2 visa interviews across Canada** on your Windows PC or Mac. It can book your first appointment or look for an earlier date while you keep your current booking. You control your login without sharing your password with a booking agent.

> **Connecting only checks your status. Once you start auto-booking or authorize a move, Visy can submit a real request for everyone on your application.** Tests use simulated accounts and local pages. Compatibility with the live appointment site remains unverified. Review its rules before use. Availability depends on the consulate.

## Run Visy on Windows

The preview targets **Windows 11 x64** with Google Chrome installed. The portable build includes Python and runs without administrator access.

1. Sign in to GitHub and open [Windows builds](https://github.com/icedtinat/visy/actions?query=branch%3Acodex%2Fwindows-preview). Choose the most recent successful run on `codex/windows-preview` and download `visy-windows-x64` under **Artifacts**. The download expires after 14 days. You can also [run from source](#run-from-source).
2. Extract the download, then extract **all** of `Visy-Windows-x64.zip`. Keep `_internal` next to `Visy.exe`. To verify the archive, compare the PowerShell output of `Get-FileHash .\Visy-Windows-x64.zip` with the accompanying SHA-256 file.
3. Double-click `Visy.exe`. The dashboard opens in its own Chrome app window. Connecting an account opens the official website in another window. Minimize Visy to keep monitoring. Select **Stop & Quit** in Visy to exit.

The preview is unsigned. If Windows blocks it, keep your security settings enabled and use the source version or wait for a signed build.

## Install on Your Mac

**Test build 0.3.0** requires an Apple silicon Mac running macOS 14 or later. Install Google Chrome in Applications and unlock your login Keychain. The desktop app includes Python and its dependencies, so you can skip Terminal.

The Mac test package is for review. If you do not have a copy, [run from source](#run-from-source).

1. Open `Visy-0.3.0-macOS-arm64.dmg` and drag **Visy** into **Applications**.
2. Eject the disk image. Double-click **Visy** in Applications each time you want to start it.
3. Visy opens in its own window. When you connect, a separate Chrome window opens the appointment site for verification.

This test build has no Apple Developer ID signature or Apple notarization. If macOS blocks it, keep your security settings in place and wait for a signed build or [run from source](#run-from-source).

## Get Started in Three Steps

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
| Outdated interface | `127.0.0.1:4173/prototype.html` is an old preview. Open Visy again or use the local address printed by the source version in Terminal. |

## Where Your Data Goes

- **Passwords** are stored locally in Windows Credential Manager or macOS Keychain. Your local browser submits credentials to `ais.usvisa-info.com` to sign in or renew a session. Visy has no cloud service that receives your account or password.
- **Email, application ID, settings, logs, date history and receipts** are shared between Windows builds under `%LOCALAPPDATA%\Visy\`. The Mac app stores them in `~/Library/Application Support/Visy/`. The Mac source version uses the project's `.private/` folder separately. Some files are readable as plain text. Keep these folders, used project directories and exported CSV files private and out of cloud sync.
- **To switch applications**, stop checks and select **Settings → Disconnect Account** before reconnecting. This removes the corresponding saved password, account settings, activity logs and date history. Visy retains receipts to prevent duplicate submissions. If there's a receipt, reconnect the original account and application to verify it.

## Run From Source

Desktop users can skip this section. On the [GitHub preview branch](https://github.com/icedtinat/visy/tree/codex/windows-preview), select **Code → Download ZIP** to get the source. Extract it into a private folder with cloud sync turned off.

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
