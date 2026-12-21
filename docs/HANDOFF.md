# Development and verification

The supported desktop entry point is `app.py`. It serves the local dashboard and a same-origin API on the loopback interface. Only macOS and Toronto B2 appointments are supported. See [中文](../README.md) or [English](../README.en.md) for installation.

## Workflow

- The first connection requests a read-only check of a specific application group. A verified unbooked group can set an interview window, observation cutoff and interval. The user starts automatic booking after reviewing these settings.
- An existing appointment stops the first-booking path. A separate, single-use approval identifies the current visit. Only earlier days are eligible. The worker rechecks the original appointment before submitting. No cancellation is attempted.
- An ambiguous result locks submissions. Reconcile with the official site before clearing a failed attempt. Keep confirmed receipts. Automatic rescheduling approval is held in memory and expires when the task ends.
- The app reads credentials through macOS Keychain. Configuration, logs, observation records and receipts stay under the ignored local data directory. Only language and theme use the dashboard’s local storage.

## Run tests

Install the dependencies as described in the README and use Google Chrome for the browser regression suite. From the project root, run

```sh
.venv/bin/python -B -m unittest discover -s tests
```

The suite uses temporary storage and isolated browser contexts. Desktop integration tests use the loopback API and replace the appointment worker. Worker tests serve local fixtures and intercept external requests. Keep real credentials and sessions out of tests. Passing these checks does not verify compatibility with a live appointment site.

When sharing files, export a reviewed commit with `git archive`. Exclude local data, environment files, browser profiles and generated artifacts. Check license terms before sharing.
