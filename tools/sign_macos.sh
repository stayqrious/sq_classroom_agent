#!/bin/bash
# Used only on ephemeral hosted macOS release runners.
set -euo pipefail
mode=${1:?expected import, executable or package}
case "$mode" in
  import)
    keychain="$RUNNER_TEMP/classroom-${2:-default}.keychain-db"
    password=$(openssl rand -hex 32)
    p12=$(mktemp "$RUNNER_TEMP/signing.XXXXXX")
    trap 'rm -f "$p12"' EXIT
    printf '%s' "${APPLE_P12_BASE64:?missing certificate}" | base64 -D > "$p12"
    security create-keychain -p "$password" "$keychain"
    security set-keychain-settings -lut 3600 "$keychain"
    security unlock-keychain -p "$password" "$keychain"
    security import "$p12" -f pkcs12 -k "$keychain" -P "${APPLE_P12_PASSWORD:?missing password}" \
      -T /usr/bin/codesign -T /usr/bin/productsign
    security set-key-partition-list -S apple-tool:,apple: -s -k "$password" "$keychain" >/dev/null
    security list-keychains -d user -s "$keychain" "$HOME/Library/Keychains/login.keychain-db"
    exit 0
    ;;
  executable)
    asset=${2:?missing executable}
    codesign --verify --strict --verbose=2 -R="anchor apple generic and certificate leaf[subject.OU] = \"${APPLE_TEAM_ID:?}\" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists" "$asset"
    upload="$RUNNER_TEMP/agent.zip"
    ditto -c -k --keepParent "$asset" "$upload"
    ;;
  package)
    asset=${2:?missing package}
    productsign --sign "${APPLE_INSTALLER_IDENTITY:?}" "$asset" "$RUNNER_TEMP/signed.pkg"
    mv "$RUNNER_TEMP/signed.pkg" "$asset"
    pkgutil --check-signature "$asset" | grep -F "Developer ID Installer:" | grep -F "(${APPLE_TEAM_ID:?})"
    upload="$asset"
    ;;
  *) echo "Unknown signing step" >&2; exit 1 ;;
esac

xcrun notarytool submit "$upload" --apple-id "${APPLE_ID:?}" --team-id "${APPLE_TEAM_ID:?}" \
  --password "${APPLE_APP_PASSWORD:?}" --wait --timeout 30m --output-format json > "$RUNNER_TEMP/notary.json"
python3 -c 'import json, sys
result = json.load(open(sys.argv[1]))
print("Apple submission", result["id"], result["status"])
if result["status"] != "Accepted":
    sys.exit("Apple did not accept the submission")' "$RUNNER_TEMP/notary.json"
if [[ "$mode" == package ]]; then
    xcrun stapler staple "$asset"
    xcrun stapler validate "$asset"
    spctl --assess --type install --verbose "$asset"
fi
