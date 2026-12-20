#!/bin/sh
# Build the double-click macOS installer for every Mac:
#   tools/build_macos_pkg.sh APPLE_SILICON_BINARY INTEL_BINARY VERSION OUT.pkg
#
# The package has no files of its own: it carries both builds of the agent, and its
# post-install script runs the one for the Mac's chip with "install", so the .pkg and the
# command line install exactly the same way.
set -eu
arm=$1 intel=$2 version=$3 out=$4
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

mkdir -p "$work/scripts" "$work/resources" "$work/packages"
cp "$arm" "$work/scripts/sq-classroom-arm64"
cp "$intel" "$work/scripts/sq-classroom-x86_64"
cp "$here/macos_pkg/postinstall" "$work/scripts/postinstall"
chmod 755 "$work/scripts/"*
app="$work/scripts/StayQrious Classroom.app"
mkdir -p "$app/Contents/MacOS"
sed "s/VERSION/${version%%-*}/g" "$here/macos_pkg/Info.plist" > "$app/Contents/Info.plist"
xcrun clang -fobjc-arc -arch arm64 -arch x86_64 -mmacosx-version-min=11.0 \
  -framework AppKit -framework CoreGraphics "$here/macos_pkg/Permission.m" -o "$app/Contents/MacOS/Classroom"
if [ "${SIGNED_RELEASE:-false}" = true ]; then
  codesign --force --options runtime --timestamp --sign "${APPLE_APPLICATION_IDENTITY:?}" "$app"
  codesign --verify --strict -R="anchor apple generic and certificate leaf[subject.OU] = \"${APPLE_TEAM_ID:?}\" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists" "$app"
else
  codesign --force --sign - "$app"
fi
codesign --verify --strict "$app"
cp "$here/macos_pkg/welcome.html" "$here/macos_pkg/conclusion.html" "$work/resources/"
sed "s/VERSION/$version/" "$here/macos_pkg/distribution.xml" > "$work/distribution.xml"

pkgbuild --nopayload --scripts "$work/scripts" --identifier com.stayqrious.classroom \
  --version "$version" "$work/packages/component.pkg"
productbuild --distribution "$work/distribution.xml" --resources "$work/resources" \
  --package-path "$work/packages" "$out"
