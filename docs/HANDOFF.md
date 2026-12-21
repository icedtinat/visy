# Development and verification

The supported desktop entry point is `app.py`. It serves the local dashboard and a same-origin API on the loopback interface. Only macOS and Toronto B2 appointments are supported. See [中文](../README.md) or [English](../README.en.md) for installation.

## Workflow

- On first connection the user supplies the appointment email and password. Automatic acknowledgment of matching sign-in text is optional. The user completes any verification in the official browser window.
- The initial check is read-only. Visy discovers the application after sign-in. If it finds several candidates or none, the user opens the intended application on the official site and continues in Visy. Later checks use the saved application. Switching requires disconnecting first. A saved submission receipt ties reconnection to the original account and application.
- For a verified unbooked application, the user sets the interview window, observation cutoff and check interval before starting automatic booking.
- An existing appointment stops the first-booking path. A separate, single-use approval identifies the current visit. Only earlier days are eligible. The worker rechecks the original appointment before submitting. No cancellation is attempted.
- An ambiguous result locks submissions. Reconcile with the official site before clearing a failed attempt. Keep confirmed receipts. Automatic rescheduling approval is held in memory and expires when the task ends.
- The app stores the password in macOS Keychain and uses it to sign in to the official site through the local browser. The ignored local data directory holds the email, automatically discovered schedule ID, preferences, logs, observation records and receipts. Only language and theme use the dashboard’s local storage.

## Run tests

Install the dependencies as described in the README and use Google Chrome for the browser regression suite. From the project root, run

```sh
.venv/bin/python -B -m unittest discover -s tests
```

The suite uses temporary storage and isolated browser contexts. Desktop integration tests use the loopback API and replace the appointment worker. Worker tests serve local fixtures and intercept external requests. Keep real credentials and sessions out of tests. Passing these checks does not verify compatibility with a live appointment site.

When sharing files, export a reviewed commit with `git archive`. Exclude local data, environment files, browser profiles and generated artifacts. Check license terms before sharing.
