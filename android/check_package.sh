#!/usr/bin/env bash
# What a built APK says about itself: name, version, and that its icon is ours (AGENTS.md, before every version).
#   bash android/check_package.sh <apk> <version>
set -euo pipefail
apk=$1 version=$2
aapt2=$(ls "$ANDROID_HOME"/build-tools/*/aapt2 | sort -V | tail -1)
about=$("$aapt2" dump badging "$apk")
bad=0
want() { if grep -qF -- "$2" <<< "$3"; then echo "ok   $1"; else echo "WRONG $1: no $2"; bad=1; fi; }
want "package" "package: name='app.maatik.android'" "$about"
want "version" "versionName='$version'" "$about"
want "name" "application-label:'מעתיק'" "$about"
icon=$(sed -n "s/^application: .*icon='\([^']*\)'.*/\1/p" <<< "$about")
tree=$("$aapt2" dump xmltree --file "$icon" "$apk")
for layer in adaptive-icon background foreground monochrome; do want "icon: $layer" "E: $layer" "$tree"; done
table=$("$aapt2" dump resources "$apk")
want "icon: background colour" "#ff1e3557" "$table"
# the drawing itself: the outline round the line is in the packed foreground
front=$(grep -A1 'drawable/ic_launcher_foreground' <<< "$table" | sed -n 's/.*(file) \([^ ]*\).*/\1/p' | head -1)
want "icon: drawing" "$(sed -n 's/.*pathData="\(M268[^"]*\)".*/\1/p' android/app/src/main/res/drawable/ic_launcher_foreground.xml)" "$("$aapt2" dump xmltree --file "$front" "$apk")"
exit $bad
