# StayQrious classroom agent

A small Python service for student laptops. During class hours it:

- **locks Chrome down** by writing Chrome's **local machine policy**: block every site
  except an allowlist, turn off incognito, guest mode, extra profiles, developer tools,
  extensions and downloads, and optionally allow only edu Google accounts to sign in;
- **closes apps that aren't allowed**: on Windows every app the student opens except those in
  the allowlist (Chrome) and Windows' own processes; on macOS and Linux, listed apps (other
  browsers, games, chat apps);
- **removes everything again** when class hours end.

Class hours come from the `schedule` in the policy file (now **Mon-Fri 09:30-16:30 IST**).
Nothing in the app has them built in except the offline default: the Windows installer reads
them from the published file to show them, and `sq-classroom status` prints them.

The allow and block lists, and the schedule, are one static file,
[`site/policy.json`](site/policy.json), published by **Cloudflare Pages** at
`https://stayqrious-classroom.pages.dev/policy.json`. The agent downloads it every minute.
If it can't, it uses the last copy it downloaded, and if it has none, a **default list built
into the executable**.

## Code signing policy

Read the [Code signing policy](CODE_SIGNING.md) and [Privacy policy](PRIVACY.md)
before installation. Windows Foundation signing is proposed and subject to
approval. Only trust the publisher identified in the specific release notes.

The project is licensed under [Apache-2.0](LICENSE). Third-party components
retain their respective licenses.

## Download and install

Each release has one file per platform: no zip, nothing else to download.

| Platform | File | Install |
|---|---|---|
| Windows | `StayQrious-Classroom-Setup.exe` | Double-click it, confirm, approve the admin prompt. |
| macOS (Intel and Apple Silicon) | `StayQrious-Classroom-macOS.pkg` | Double-click it, follow the installer, enter an admin password. It installs the right build for the Mac. (`StayQrious-Classroom-macOS-AppleSilicon` and `StayQrious-Classroom-macOS-Intel` are the same agent for Terminal: `sudo ./<file> install`.) |

Get them from the repository's **Releases** page. Builds of any branch are also on each CI
run's page under **Artifacts**. On Windows, uninstall from Settings → Apps → Installed apps.
Use signed installers from Releases. Confirm the publisher before granting
administrator permission. If a security warning appears, contact the school.
Signing cannot guarantee every Windows reputation check.

The Mac .pkg is built by [`tools/build_macos_pkg.sh`](tools/build_macos_pkg.sh): it carries the
agent and a post-install script that runs `sq-classroom install`, so it installs exactly as the
command line does. It carries an Apple Silicon and an Intel build and installs the one for the
Mac's chip, on macOS 11 or later.

No Linux build is published. The code still supports Linux (see Building) if one is needed.

```
edit site/policy.json ─► merge to main ─► Cloudflare Pages ─► /policy.json ─► agent on each laptop (every minute)
                                                                                  │
                     downloaded policy ─► last downloaded copy ─► built-in default ◄┘
                                                                                  │
         during class hours: Chrome local policy + close disallowed apps; afterwards: remove
```

## Why local Chrome policy

Chrome ranks **machine (platform) policy** above Google Admin console (cloud) policy, so
the values the agent writes win for every Chrome profile on the laptop, including a
signed-in edu profile. Nothing in the Admin console has to change. The agent re-applies the
policy every 2 seconds during class, so an edit made on the device is undone almost at once.

| OS | Where the agent writes |
|---|---|
| Windows | `HKLM\SOFTWARE\Policies\Google\Chrome` (registry) |
| macOS | `/Library/Managed Preferences/com.google.Chrome.plist` |
| Linux | `/etc/opt/chrome/policies/managed/sq_classroom.json` (and `/etc/chromium/...`) |

On Windows and macOS, the agent saves existing values before class and restores them at
cleanup when the current values still match its writes. Settings overwritten by older builds
cannot be reconstructed. Linux uses a separate file. To confirm what applies on a
device, open `chrome://policy`.

## Policy format

[`site/policy.json`](site/policy.json) (the built-in default in
[`sq_classroom/default_policy.py`](sq_classroom/default_policy.py) has the same shape):

| Key | Meaning |
|---|---|
| `version` | Integer. Bump it on every change. The agent refuses a downloaded policy older than the one it has cached. |
| `expires_at` | ISO 8601 with timezone, or `null`. An expired policy is not used. |
| `schedule` | `timezone`; `windows` (`days` 1 = Monday … 7 = Sunday, `start` and `end` as `HH:MM`, end not included); `skip_dates` (holidays, `YYYY-MM-DD`). |
| `chrome` | Chrome policy name → value, written as local policy during class. Any [Chrome policy](https://chromeenterprise.google/policies/) works. |
| `processes` | One section per OS, `windows`, `macos` and `linux` (or one set of rules for all). Each has `mode` (`blocklist` or `allowlist`), `allow` and `block`: process names, case-insensitive (`chrome.exe` on Windows, `Discord` on macOS). `allowlist` closes every app the student runs except those in `allow` and the OS's own processes; `blocklist` closes only those in `block`. `block` always wins. |

Useful `chrome` entries:

- `URLBlocklist: ["*"]` with `URLAllowlist: [...]`: only the listed sites open. A bare host
  (`stayqrious.com`) covers its subdomains. List every host the class needs as a page or
  frame: video calls (`8x8.vc`, `daily.co`), Google sign-in (`accounts.google.com`),
  embedded videos.
- `RestoreOnStartupURLs`, `HomepageLocation`, `NewTabPageLocation`: open StayQrious instead
  of a blocked page. Chrome ignores these on Windows PCs that aren't domain-joined.

## Chrome profiles

The agent doesn't restrict which Google account a Chrome profile uses. `BrowserSignin: 2`
with `RestrictSigninToPattern` would allow only `@stayq.edu.in` profiles, but Chrome can then
**delete** a profile whose account doesn't match, so they are not used. During class, guest
mode and adding new profiles are turned off; existing profiles are untouched.

## Time: the laptop's clock is never used

After an offline reboot, connect to the internet so the agent can recover the timetable.
If the server stays unreachable, policy v10 and the new built-in default limit restrictions
to the first 30 minutes of uptime. This also releases restrictions during a real class if
time remains unknown. Reconnecting resumes the normal timetable. Simply losing the
internet after a successful time sync does not start this timeout.

Set `schedule.offline_limit_minutes` to 1–1440 minutes or omit it for an unlimited wait.
Older clients ignore this field. A previously cached policy without this field retains
the old behavior until it refreshes. The status command shows recovery instructions
and the remaining wait in `seconds_until_change`.

Class hours are worked out from the policy server's time, not the laptop's clock, so changing
the clock (even with the internet off) changes nothing:

- Every download of `policy.json` includes Cloudflare's current time (the `Date` header).
- Between downloads the agent counts forward with the system's uptime counter, which the clock
  setting can't change and which keeps counting during sleep.
- It saves that reference (`trusted_time.json` in the data folder), so a restarted agent
  carries on. A reboot resets the counter, so then the time is unknown until the server answers.
- While the time is unknown, `schedule.when_time_unknown` decides: `"restrict"` (default)
  applies class rules, `"allow"` doesn't. The agent tries the server every 30 seconds meanwhile.

`sq-classroom status` shows `time` and `time_source`.

## Saving work when class starts

Windows and Mac try to display a save reminder within two minutes of class and again
at the start. Chrome rules start immediately. After a
20-second grace period the agent requests a normal quit for disallowed apps. Apps still
disallowed at least 15 seconds after the request can be forcibly closed. Apps opened later
get the quit period too. Notifications and normal quit depend on the desktop session and
OS permissions. Save work before class, since unsaved changes can still be lost.

## Apps on Windows: only the allowlist runs

During class, Windows closes every program the student starts unless its name is in
`processes.windows.allow`. Today that is Chrome only (`chrome.exe` and its helpers). Windows'
own processes (the desktop, Start menu, sign-in, input, printing, accessibility tools) are
never closed: see `ESSENTIALS` in [`sq_classroom/processes.py`](sq_classroom/processes.py).

To allow another app, add its process name (as Task Manager's **Details** tab shows it, e.g.
`zoom.exe`) to `processes.windows.allow` in `site/policy.json`, bump `version` and merge.

**Names alone aren't trusted**, since a student could rename a game to `chrome.exe` or
`explorer.exe`. An allowed name is kept only if the program is genuine:

| Program | Kept only if |
|---|---|
| Windows' own processes | it runs from Windows' protected folders (or Defender's) |
| Chrome | it runs from Program Files, or is signed by Google (Chrome installed for one user) |
| Other allowed apps | it runs from Program Files, or is signed by the publisher in the entry |
| StayQrious setup file | it is the same file as the installed agent |

For an app that installs into the user's own folder (Zoom, for example), name its publisher as
the signature shows it (file Properties → Digital Signatures):
`"zoom.exe@Zoom Video Communications, Inc."`.

Before rolling out, run `sq-classroom status` on a typical student laptop: its
`would_close_in_class` list shows every running program that class hours would close. Laptop
makers' helpers (brightness keys, audio panels) may show up there; add any that are needed.

macOS and Linux run many background programs as the student, so an allowlist would close
those too. There the agent closes only the apps in `block`.

## Changing the website allowlist

1. Edit [`site/policy.json`](site/policy.json), for example on GitHub with the pencil icon,
   and add one to `version`.
2. Merge the change into `main`. CI checks the file is a valid policy on every push.
3. Cloudflare Pages publishes it within a minute or two, and laptops pick it up within
   a minute. No rebuild or reinstall is needed.

### One-time Cloudflare Pages setup

In the Cloudflare dashboard: **Workers & Pages → Create → Pages → Connect to Git**, then:

| Setting | Value |
|---|---|
| Repository | `stayqrious/sq_classroom_agent` |
| Project name | `stayqrious-classroom` (this gives `stayqrious-classroom.pages.dev`) |
| Production branch | `main` |
| Framework preset | None |
| Build command | See production signing below |
| Build output directory | `site` |

If the project name has to be different, change `POLICY_URL` in
[`sq_classroom/config.py`](sq_classroom/config.py) to match. A custom domain such as
`classroom.stayqrious.com` can be added later under the project's **Custom domains**; change
`POLICY_URL` to it then.

Nothing caches the file: [`site/_headers`](site/_headers) sends `Cache-Control: no-store`,
and the agent asks for a fresh copy (`Cache-Control: no-cache`) with a changing `?t=` query
parameter, so even a proxy on a home or school network can't hand it an old copy. Cloudflare
clears its own edge copy on every deploy.

### Required signing for production policies

Keep the plain feed during migration. New releases use `policy.signed.json`. Production
signing and updater signing use separate keys.

1. Generate a dedicated key offline with `python tools/sign_policy.py keygen --out policy.key`.
   Keep a secure backup. Put only the printed public hex in the GitHub Actions repository
   variable `POLICY_PUBLIC_KEY`. Do not commit the private file.
2. In Cloudflare Pages set the production-only encrypted secret `POLICY_SIGNING_KEY` to
   the file contents. Never expose the key to preview branches. Use the build command
   below and keep `site` as the output directory. Protect changes to main and build scripts.

   ```sh
   if [ "$CF_PAGES_BRANCH" = main ]; then
     python -m pip install PyNaCl && python tools/policy_feed.py publish
   fi
   ```

3. Deploy Pages before releasing. CI checks that the live signed policy matches this
   revision before embedding the public key. If Pages is still deploying, rerun CI when
   it finishes. Missing keys, invalid signatures or mismatches stop the release build.
4. Confirm a release build reports a remote policy in `status`. Keep serving both feeds
   while older agents are in use. A new signing key requires a coordinated client update.

The native installation tests pass explicit local files with `--policy-url file:///`.
Those administrator-supplied fixtures use a separate cache. Never install a production
service with a test URL. The normal service requires signatures for the remote feed and cache.

## Releasing and automatic updates

Maintainers should follow [the signing checklist](RELEASE.md). Main builds are
**candidates**. A release requires a verified Windows installer, a main
workflow dispatch and successful Apple notarization and native tests. Ordinary
pushes never publish. Compatible enrolled laptops update automatically.

To check that updates work, run **Check updates of the published release** from the Actions tab.
It installs the files on the Releases page on Windows, an Intel Mac and an Apple Silicon Mac, and
checks that each accepts an update signed with the real key and refuses one signed with any other.
It publishes nothing.

Builds of any other branch (the CI run's **Artifacts**) are dev builds: their version has a
`-dev.<run number>` suffix, e.g. `0.1.0-dev.45`, shown by `--version`, `status`, Settings > Apps
and the Mac installer. They are never published, and are built without the update key, so a dev
build installed for testing doesn't update itself. Installing a release over it replaces it.

Families download from the Releases page. Installed laptops (from the first build
with the updater onwards) then update themselves:

1. Every 15 minutes, **outside class hours only**, the agent reads `latest.json` and checks its
   signature against the public key built into it. It ignores anything not signed with
   `UPDATE_SIGNING_KEY`.
2. If the version is newer, hasn't failed on this laptop before, and the laptop is in the
   rollout share, it downloads the file for its OS and chip and checks its SHA-256 against the
   signed manifest.
3. It starts an update helper: a copy of the current version. The helper runs the new file's
   `install` (the same in-place upgrade as a manual reinstall), then waits up to 5 minutes for
   the new agent to report that it has run fine for 30 seconds.
4. If it does, done. If it doesn't, the helper reinstalls the previous version and records the
   new one as failed on this laptop, so it isn't tried again. Publish a higher version to fix it.

Updates normally need no interaction. Device security software can still intervene. The helper's log is
`updates/update.log` in the install folder; `sq-classroom status` shows the update state.

**Gradual rollout:** set the repository variable `UPDATE_ROLLOUT_PERCENT` (e.g. `10`) before
merging, so only that share of laptops takes the new version. Raise it later, without a new
build, with **Actions → Rollout → Run workflow** ([`rollout.yml`](.github/workflows/rollout.yml)).
A laptop that is in a 10% rollout stays in when it's raised to 50%.

### One-time setup

1. **Make this repository public** (Settings → General → Danger Zone → Change visibility), so
   laptops can download releases without signing in. It contains no secrets: the signing key
   lives only in GitHub's secrets. Keep "Require approval for first-time contributors" on
   under Settings → Actions, so outsiders' pull requests don't run CI unreviewed.
2. **Create the update signing key:** run `openssl rand -hex 32` (macOS, or Git Bash on
   Windows) and keep the output somewhere safe, e.g. a password manager. Whoever has it can push
   software to every laptop.
3. **Add it as a secret:** Settings → Secrets and variables → Actions → New repository secret,
   named `UPDATE_SIGNING_KEY`. Keep the same key across versions.
4. Complete [release signing](RELEASE.md) and install the signed build once with
   administrator permission. A build without the trusted update key needs a manual upgrade.

## Building

Check `POLICY_URL` and, if wanted, the public key in
[`sq_classroom/config.py`](sq_classroom/config.py). Then build on each OS:

```sh
pip install -e '.[dev]'
python -m nuitka --onefile --output-filename=sq-classroom sq-classroom.py        # macOS (on each chip) / Linux
python -m nuitka --onefile --output-filename=StayQrious-Classroom-Setup.exe sq-classroom.py    # Windows
```

- **Mac:** build once on an Apple Silicon Mac and once on an Intel Mac, then combine them with
  `tools/build_macos_pkg.sh APPLE_SILICON_FILE INTEL_FILE VERSION StayQrious-Classroom-macOS.pkg`.
- **Linux** (not built by CI): Nuitka also needs `patchelf`.
- **Sign the binaries** (Windows Authenticode, Apple Developer ID plus notarization).
  Otherwise antivirus tools will flag a program that runs as SYSTEM and closes other apps.
  The Mac .pkg needs a **Developer ID Installer** certificate (`productbuild --sign`) and
  notarization (`xcrun notarytool submit --wait`, then `xcrun stapler staple`); then it opens
  with a plain double-click.

## Installing

The executable installs itself; there is nothing else to download. Installing needs admin
rights once, because the agent runs as SYSTEM or root (it has to, to write machine policy).

**Windows:** double-click `sq-classroom.exe`. It asks "Install StayQrious Classroom on this
PC?", then shows the Windows admin prompt (UAC), and confirms when it's done. It:
- copies itself to `C:\Program Files\StayQrious\Classroom\`, which only administrators can change;
- registers a SYSTEM scheduled task, "StayQrious Classroom Agent", that starts at boot, and
  starts it;
- adds **StayQrious Classroom** to Settings → Apps → Installed apps, where it is uninstalled
  like any other program.

A parent must acknowledge the notice about planned classroom screenshots. This
version cannot capture or upload them. Windows offers no advance grant for a future
window picker. From a terminal read `sq-classroom.exe --help` and use
`sq-classroom.exe install --acknowledge-screen-notice` and `sq-classroom.exe uninstall`. In a
PowerShell that isn't running as administrator, these ask for admin rights and report the
result in a dialog box.

**macOS:** use the .pkg in the student’s login. A parent must approve Screen
Recording for StayQrious Classroom before the system service is installed.
Cancel or deny to stop setup. If needed, enable it in System Settings → Privacy
& Security → Screen Recording, then retry the package. Run
`sudo /Library/StayQrious/Classroom/sq-classroom uninstall` to remove the agent.
The Mac grant belongs to the app in that login. A future feature must check
access again. Automatic binary updates do not grant permission or install the
app on older devices. Use the .pkg once on those Macs.

**Linux:** `sudo ./sq-classroom install` and `sudo sq-classroom uninstall`.
The LaunchDaemon in `/Library` (macOS) or systemd service in `/opt` (Linux) starts at
boot.

### Optional Sentry diagnostics

Setup offers warning and error reports separately from required classroom
features. Sending is selected by default for new installs. Choose No on
Windows, clear the Mac checkbox, or pass `--diagnostics off` when installing
from the command line. This preference never changes classroom policy,
schedule or update requests. [What gets sent](PRIVACY.md#optional-error-reports).

Use the installed executable with `configure` to view the local preference and
whether the build has a destination. Run `configure --diagnostics off` or
`configure --diagnostics on` as an administrator to change it. No service
restart is needed. Updates preserve the preference. A missing or damaged
preference disables reporting at runtime.

**If the agent is killed** (Task Manager's End task, Activity Monitor's Force Quit, `kill`), it
starts again by itself:

| OS | How | Back within |
|---|---|---|
| Windows | The scheduled task also fires every minute; it runs only one copy at a time, so this does nothing while the agent runs and starts it again once it has been ended | 1 minute |
| macOS | launchd `KeepAlive` | about 10 seconds |
| Linux | systemd `Restart=always`, with no limit on restarts | 5 seconds |

A student without admin rights can't end it anyway: it runs as SYSTEM or root, and Task
Manager or Activity Monitor refuse. CI kills the agent on all three and checks it comes back.

Running `install` again over an existing install upgrades it in place. `uninstall` stops the
agent, removes the Chrome policy it wrote and deletes its files.

Other commands:
- `sq-classroom status` prints the policy in use and whether class hours are active.
- `sq-classroom cleanup` removes the Chrome policy without uninstalling.

The log is `agent.log` in the data directory (`%ProgramData%\StayQrious\Classroom`,
`/Library/Application Support/StayQrious/Classroom`, `/var/lib/sq-classroom`).

CI installs and uninstalls the built executable on Windows, Apple Silicon Mac and Intel Mac runners on every
push, and checks that the service starts.

## Testing

```sh
pip install -e '.[dev]' && pytest
```

## Known limits

- **A student who is an admin on the laptop** can stop or uninstall the agent. It can't
  prevent that; a heartbeat to the coach dashboard is the natural next step for spotting it.
- **Chrome's restrictions on unmanaged Windows PCs:** a few policies are ignored on Windows
  PCs that aren't domain-joined (the start-page ones above, for example). Check
  `chrome://policy` on a real student laptop, which shows any ignored policy with a reason.
- **Windows app allowlist:** tested on CI's Windows Server runners, not yet on a student's
  Windows 10/11 laptop. Check `would_close_in_class` from `sq-classroom status` on one first.
- **macOS:** the Managed Preferences writer is unit-tested but not yet tried on a Mac.
  Verify it with `chrome://policy`.
- **Automation tools stop working during class:** `DeveloperToolsAvailability: 2` also turns
  off Chrome's remote-debugging interface, so tools like Playwright can't drive Chrome then.
- **After a reboot with no internet, the time is unknown:** the agent keeps time from the policy
  server's clock and the system's uptime counter, never the laptop's clock (see "Time" above).
  Rebooting resets the counter, so until the server is reachable class rules apply
  (`when_time_unknown: "restrict"`), even outside class hours.
