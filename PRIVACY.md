# StayQrious Classroom privacy policy

## What happens on the laptop

An administrator installs a background agent for the entire device. Windows uses
a scheduled task running as SYSTEM. macOS uses a launch daemon running as root.
The agent starts at boot. During class it sets local Chrome policies and closes
disallowed applications. This can affect parents and other users. Save work
before class. After an offline reboot restrictions may apply outside normal hours
until the agent can confirm the time.

To enforce app rules the agent inspects running program names, user accounts
and executable paths locally. On Windows it may check program signatures.
Local files include the policy cache, timing reference, policy state, update
history, a random rollout identifier and rotating logs. Logs may include names
of closed programs and errors. The identifier selects the update group locally.

## Screen access at setup

The school plans to introduce remote screenshots during class. No screenshots
or audio are captured, saved or sent in this version. Windows setup requires
acknowledging this plan. That does not grant capture access or authorize uploads.
On Mac, a parent should run setup while signed in to the student’s account.
Setup requests Screen Recording for the StayQrious Classroom app in that login.
This permission can cover the entire display, including private windows.
It does not grant access in other accounts. The check stays on the Mac.
Cancel to decline. Review or revoke it in System Settings → Privacy & Security →
Screen Recording (called Screen & System Audio Recording on newer versions).
Revocation does not stop the existing classroom rules.

## Connections

The installer may request the schedule. During use the agent periodically
downloads rules and obtains the server time from the school's Cloudflare Pages
endpoint. Update-enabled builds check GitHub Releases outside class and download
updates when eligible. These requests expose normal network information such as
the IP address, request time, requested URL and user agent to the hosting
providers. See [Cloudflare's privacy policy](https://www.cloudflare.com/privacypolicy/)
and [GitHub's privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).
Operating systems may contact certificate authorities to check signatures.

The agent has no analytics upload. It does not send browsing history, screenshots,
keystrokes, account names, process lists, logs or the rollout identifier to
StayQrious, SignPath or the download services. SignPath receives a build artifact
and build information during release preparation. It is not a client service.

## Your choice

Only install with the device owner's permission. Cancel installation to decline.
The network requests above provide policy and updates. There is no optional
telemetry. To stop the service and its requests, uninstall it as an administrator.

* Windows — Settings → Apps → Installed apps → StayQrious Classroom → Uninstall.
* Mac — run `sudo /Library/StayQrious/Classroom/sq-classroom uninstall` in Terminal.

For privacy questions contact the school through its usual support channel.
Do not post student data or unredacted logs in public GitHub issues.
