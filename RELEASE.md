# Signed family releases

## One-time setup

Protect main and restrict who can dispatch CI, change signing variables and
approve releases. Keep secrets out of pull requests and untrusted branches.
Use fresh GitHub-hosted runners. Keep the existing update key backed up and stable.
A laptop needs one administrator-approved install with that key. Development builds,
unkeyed releases and clients with a different key require a manual upgrade.

* Enroll the organization in Apple's Developer Program. Export Developer ID
  Application and Developer ID Installer certificates with their private keys as
  separately encrypted PKCS#12 files. Set Actions secrets
  `APPLE_APPLICATION_P12_BASE64`, `APPLE_APPLICATION_P12_PASSWORD`,
  `APPLE_INSTALLER_P12_BASE64`, `APPLE_INSTALLER_P12_PASSWORD`, `APPLE_ID` and
  `APPLE_APP_PASSWORD` (app-specific password). Set variables `APPLE_TEAM_ID`,
  `APPLE_APPLICATION_IDENTITY` and `APPLE_INSTALLER_IDENTITY` to the team ID and
  full certificate names including team ID. Test notarization on both chip families.
* Obtain a publicly trusted Windows organization code-signing certificate. Keep
  the key in its token or approved signing service. Set the Actions variable
  `WINDOWS_SIGNER_SHA256` to the SHA-256 fingerprint of the leaf certificate
  (64 hex digits, no separators). Update the pin on renewal. The SHA-1 selector in
  SignTool only selects the installed certificate.
* Set `UPDATE_SIGNING_KEY` as described in README. This signs the update manifest,
  separate from platform certificates and classroom policy keys. Verify that
  production devices can read GitHub Releases without credentials.

## Optional Sentry destination

Set the repository Actions variable `SENTRY_DSN` to the school project's public
HTTPS client DSN before building main. The DSN is embedded in the executable.
Do not use a personal API token or a DSN containing a secret. Leave it empty
for builds with no Sentry destination. Pull requests never embed it. Verify the
Sentry project's IP storage, data scrubbing, retention and team access settings
before distribution. Obtain approval for the default choice where required.

Test both installer choices. Use `configure` to verify the saved choice and
destination status. With a test project, verify that a policy failure creates
only the fields listed in PRIVACY.md when enabled and no event when disabled.
Local file policy tests never submit reports. Check upgrade and rollback with
an existing opt-out. Approval by SignPath Foundation is a separate decision.

## Each release

1. Bump `sq_classroom/__init__.py` and merge after review. Wait for main CI to
   pass. Record its full commit SHA. Download only the Windows installer artifact
   from that run and extract the EXE in a clean folder. Do not distribute CI artifacts.
2. On a trusted Windows workstation use the Windows SDK SignTool and
   the timestamp URL supplied by your CA. In PowerShell replace the placeholders.

   ```powershell
   $file = "StayQrious-Classroom-Setup.exe"
   $commit = "<full main SHA>"
   signtool sign /sha1 "<certificate-thumbprint>" /fd SHA256 /tr "<timestamp-url>" /td SHA256 $file
   if ($LASTEXITCODE) { throw "Signing failed" }
   signtool verify /pa /all /v $file
   if ($LASTEXITCODE) { throw "Signature verification failed" }
   (Get-FileHash $file -Algorithm SHA256).Hash
   gh release create "stage-$commit" $file --draft --target $commit --title "Private signing stage" --notes "Never publish this draft" --repo stayqrious/sq_classroom_agent
   ```

3. Confirm main is still that SHA. In Actions → CI → Run workflow select main and
   enter the **signed file** SHA-256 from step 2. Leaving it blank only runs CI.
   CI checks the timestamp, certificate, version and exact signed file. Mac builds
   are signed during compilation and notarized. CI signs, notarizes and staples
   the universal installer. The manifest hashes the final signed executable bytes.
   No new release is published if the version has already shipped.
4. Start with a small `UPDATE_ROLLOUT_PERCENT` configured before dispatch.
   Verify the published assets on clean devices and run **Check updates of the
   published release**. Check the installed version, rollback and publisher before
   expanding via **Rollout**. Delete the staging draft after successful publication.
   Never publish the draft or direct parents to it.

After enrollment the agent checks outside class hours and rolls back unhealthy
updates. Families normally need no action. Windows SmartScreen can still display
a warning for a new download. Contact support for any unexpected warning.

## SignPath Foundation route for Windows

This optional route replaces the token and draft steps for a Foundation-signed
release. It does not require a Windows certificate purchase. Read the
[Code signing policy](CODE_SIGNING.md) and [Foundation conditions](https://signpath.org/terms).
A public repository and this workflow do not guarantee acceptance.

### Before applying

1. Confirm the right to release all project code under Apache-2.0. Review bundled
   dependencies, notices and redistribution rights, including Python and the
   Nuitka runtime. Do not include proprietary project components or use commercial
   dual licensing. Verify the current roles, require MFA, protect main and require
   independent reviews. Review system-wide app closure and Chrome policy changes
   with the Foundation. Provide actual adoption and maintenance evidence.
2. Link the signing and privacy policies on each download page, including existing
   release pages, without claiming old downloads were signed. Apply through
   [SignPath Foundation](https://signpath.org/). Only the project team may apply.
3. After acceptance, connect the approved repository to the GitHub trusted build
   system and install the GitHub App as required. Configure origin checks for this
   repository, `refs/heads/main`, `.github/workflows/ci.yml`, GitHub-hosted builds
   and manual approval of **every** submission. Import
   [windows.xml](.signpath/windows.xml) as the artifact configuration. The archive
   must contain only the one installer. The required version is the numeric
   release version followed by `.0`. Confirm the metadata restrictions in SignPath.
4. Create the GitHub environment `signpath` restricted to protected main with
   required reviewers. Set `SIGNPATH_API_TOKEN` as an environment secret for a
   submitter with no approval rights. Set environment variables
   `SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG`,
   `SIGNPATH_SIGNING_POLICY_SLUG`, `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG`
   and `SIGNPATH_SIGNER_SHA256`. Obtain the last value independently from the
   approved signing certificate (64 hex digits). Reconfirm it at renewal.
   Keep the existing update signing key. Do not store tokens in the repository.

### Signing and release

Run CI manually on main. Leave the manual Windows hash blank and select
`candidate` to test the Windows integration without publishing. A real signing
request requires Foundation approval and the team's manual approval. The token
is only used after native CI succeeds. Verify the signed artifact and install it
on a clean test PC. The original build artifact remains unsigned.

For distribution select `release` with a new version and the Apple credentials
above. This runs a fresh build and requires a new approval. The publish job
verifies the digest of the signed installer before generating the update
manifest. A rejected, expired or failed signing request must stop publication.
Never publish the original unsigned artifact as a substitute. With SignPath
disabled the separate hardware signing route remains available.

## Test screen permission before distribution

On a clean Mac for each architecture, run the signed .pkg in the student login.
Cancel setup and deny Screen Recording separately. Neither should start a new
service. Retry, approve in System Settings and verify the permission is listed
for StayQrious Classroom. Check that a different login has no grant. Revoke
access and verify the next manual setup checks again. Exercise Quit & Reopen.
CI checks the packaged executable and runs the extracted postinstall with a
local test policy. It cannot interact with the macOS privacy dialog.

Check both Windows answers before UAC. Acknowledgement never authorizes
capture. Test an unattended update on existing devices. Use the new installer
for a one-time enrollment on older devices. Binary updates carry no permission
app. Do not treat a prior installation as proof of current screen access.
