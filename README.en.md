# Visy · Let Your Mac Watch For U.S. Visa Interviews

[简体中文](README.md) · English

Visy checks for **U.S. B2 visa interview appointments in Toronto** on your Mac. It can book your first appointment within a date range you choose. If you already have an appointment, you can authorize a separate search for an earlier date. You keep control of your login without giving a booking agent your password.

> **Starting auto-booking or authorizing rescheduling allows Visy to submit real appointment requests.** The flows have been tested locally. Compatibility with the live appointment site has yet to be verified with a real account. Check the site's rules before use. An appointment depends on the site releasing a suitable slot.

## Install on Your Mac

You need macOS, an unlocked login Keychain and Python 3.13. On GitHub, select the version you want, then choose **Code → Download ZIP**. Extract it to a private folder with cloud syncing turned off.

Open Terminal, type `cd` followed by a space, drag the extracted project folder into Terminal and press Return. Make sure the folder contains `app.py`, then run these commands.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Visy uses Google Chrome when installed in Applications. If you don't have Chrome, run `python -m playwright install chromium` once.

**Launch Visy** from the project folder with the command below. Use the same command each time you reopen Visy.

```sh
.venv/bin/python app.py --open
```

Your browser should open the local dashboard. If it doesn't, copy the full `http://127.0.0.1` address from Terminal, including the port number.

## Get Started in Three Steps

### 1. Connect Your Account

In Visy, select **Connect Account**, enter the email and password you use on the appointment website, then select **Connect & Check**. After sign-in, Visy finds your application and checks for an existing interview. This step won't book or change an appointment.

- **If the site asks for verification**, complete it in the appointment window Visy opened. You can acknowledge the sign-in statement yourself. If you've read it and authorized automatic acknowledgment, Visy checks the box only when the wording matches.
- **If you have several applications or Visy can't find yours**, open the one you want in the appointment window. Check everyone listed on the application, then return to Visy and select Continue. Visy will use the same application for future checks.

### 2. Choose Your Dates and Check Interval

Set the earliest and latest interview dates you can attend. Both dates count. Visy uses Toronto time. The observation end date controls how far ahead Visy looks in the calendar and can match your latest interview date. Choose checks every 5, 15, 30 or 60 minutes. A busy site can delay checks.

| Appointment Status | Next Step |
| --- | --- |
| No appointment | Select **Start Auto-Booking**. Visy tries the earliest available time on the earliest eligible day it finds. |
| Already booked | Check your current appointment and select a range ending before that day. Select **Start Auto-Rescheduling**, review the details, then choose **Authorize & Start**. Visy uses the site's rescheduling process without first canceling your appointment. |
| Unclear | Verify the application group and appointment on the website, then check again in Visy. Visy pauses submissions until it can confirm your status. |

### 3. Keep Visy Running and Check the Result

Keep your Mac awake and online. Leave Terminal and the appointment window open. If no suitable slots appear, Visy keeps checking. The history shows changes detected between checks, so it can be empty at first.

- **To pause or quit**, select **Pause Monitoring** first. Closing the dashboard tab may leave monitoring active. After an unexpected interruption, reopening Visy can resume a first-booking search. Rescheduling requires a fresh check and authorization.
- **After submission**, verify the final result on the appointment website. If the outcome is unclear, keep the local receipt. Clear the duplicate-submission lock only after confirming on the site that the request failed.

## Where Your Data Goes

- Visy stores your password in macOS Keychain. When signing in or renewing a session, the local browser submits your credentials to the appointment website at `ais.usvisa-info.com`. Visy has no cloud service that receives your account or password.
- Your email, the application ID Visy finds automatically, preferences, logs, date history and submission receipts live in the project's `.private/` folder. Some files are readable as plain text. Keep this folder out of sync services and shared archives. Avoid sharing a copy of the project folder after use.
- To switch applications, select **Disconnect Account** in **Settings**, then reconnect. Disconnecting removes the corresponding Keychain password, account settings, activity logs and date history. Visy keeps submission receipts to prevent duplicate requests. If a receipt exists, you must reconnect with the original account and application. Keep any exported CSV files private.

## License

Use Visy only for your own account and appointment. Commercial use, resale and redistribution are prohibited. You may not monitor or book for others, even for free. See the [project license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).
