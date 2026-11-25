#!/bin/sh
# Build the double-click macOS installer: tools/build_macos_pkg.sh BINARY VERSION OUT.pkg
#
# The package has no files of its own: its post-install script runs the agent binary it
# carries with "install", so the .pkg and the command line install exactly the same way.
set -eu
binary=$1 version=$2 out=$3
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

mkdir -p "$work/scripts" "$work/resources" "$work/packages"
cp "$binary" "$work/scripts/sq-classroom"
cp "$here/macos_pkg/postinstall" "$work/scripts/postinstall"
chmod 755 "$work/scripts/sq-classroom" "$work/scripts/postinstall"
cp "$here/macos_pkg/welcome.html" "$here/macos_pkg/conclusion.html" "$work/resources/"
sed "s/VERSION/$version/" "$here/macos_pkg/distribution.xml" > "$work/distribution.xml"

pkgbuild --nopayload --scripts "$work/scripts" --identifier com.stayqrious.classroom \
  --version "$version" "$work/packages/component.pkg"
productbuild --distribution "$work/distribution.xml" --resources "$work/resources" \
  --package-path "$work/packages" "$out"
