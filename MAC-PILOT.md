# Chrome-only Mac desktop pilot

Windows stays on its strict allowlist. Mac production keeps the existing blocklist.
On an isolated test Mac with a signed-in user, generate a separate policy and preview
the matching apps first. Run from the repository with the development dependencies
installed. Use a temporary data directory so the preview cannot change the live cache.

```sh
pilot=$(mktemp -d)
python tools/mac_pilot.py > "$pilot/pilot.json"
SQ_CLASSROOM_DATA_DIR="$pilot/state" python -m sq_classroom status --policy-url "file://$pilot/pilot.json"
```

Check that the source is remote and inspect `would_close_in_class`. Test a visible
non-class app, Chrome, Finder, accessibility software, an agent with no windows and
switching users. A blank inventory can mean there is no usable console session.
Add needed bundle identifiers to the pilot allowlist before trying enforcement.

For an enforcement trial, serve the pilot file from a separate trusted HTTPS staging
endpoint providing the Date header. On a disposable Mac with all work saved, use a
development build with `install --policy-url https://<staging-host>/pilot.json`.
Uninstall the test agent afterwards. Keep the pilot out of the production feed.
Do not use a local file for enforcement because it does not supply trusted time.

The pilot considers only regular apps reported by AppKit for the console user, with
matching PID and executable path. A missing inventory skips app enforcement for that
tick. Background processes, other sessions and essentials are excluded. Bundle IDs
identify apps for this test and do not verify the publisher. Test on Intel and Apple
Silicon before considering a wider rollout.

## Mac background and system apps

WindowServer, audio, input methods, network helpers, Chrome helpers and other
non-regular jobs stay outside the desktop inventory. The Mac-specific
`SYSTEM_INTERFACES` list also protects system copies of Finder, Dock, System
Settings, VoiceOver, keyboard and printing interfaces, login and authentication
dialogs. This is a limited list, so regular apps such as Safari still get the
class rules. Include any third-party accessibility apps your students require in
the test allowlist.
