#!/usr/bin/env bash
# Run one visible, disposable startup check. No MCP writes or shared Wine prefix.
set -eu

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
exe="$repo/artifacts/controlled-mcp-pitch/e79ddb52/app/Dn-FamiTracker.exe"
src="$repo/artifacts/controlled-pitch-acceptance/native-e79ddb52-startup03"

: "${DISPLAY:?Run this script from a terminal in your graphical desktop session}"
auth="${XAUTHORITY:-$HOME/.Xauthority}"

printf '%s  %s\n' \
  a5f8c8fb6e0f7c5a1a4c101d06b52f5273ba6803746b1cbac3bc0dec8cc86ac2 \
  "$exe" | sha256sum -c -

root=$(mktemp -d "$repo/artifacts/controlled-pitch-acceptance/manual-visible-XXXXXX")
mkdir -m 700 "$root/home" "$root/config" "$root/cache" \
  "$root/data" "$root/runtime" "$root/tmp"

cp "$src/fixtureA.ftm" "$root/fixtureA.ftm"
# Keep Wine's default audio drivers; never copy the automated no-audio registry.
printf '%s\n' \
  'REGEDIT4' \
  '' \
  '[HKEY_CURRENT_USER\Software\Dn-FamiTracker\General]' \
  '"Check for new versions"=dword:00000000' \
  '"Single instance"=dword:00000000' \
  '"Wave preview"=dword:00000000' \
  '[HKEY_CURRENT_USER\Software\Dn-FamiTracker\Sound]' \
  '"Volume"=dword:00000000' \
  '' > "$root/startup.reg"
winroot="Z:${root//\//\\}"

runwine() {
  env -i PATH=/usr/bin:/bin LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    HOME="$root/home" XDG_CONFIG_HOME="$root/config" \
    XDG_CACHE_HOME="$root/cache" XDG_DATA_HOME="$root/data" \
    XDG_RUNTIME_DIR="$root/runtime" \
    TMPDIR="$root/tmp" TEMP="$root/tmp" TMP="$root/tmp" \
    WINEPREFIX="$root/wine-prefix" WINEARCH=win64 \
    DISPLAY="$DISPLAY" XAUTHORITY="$auth" \
    WINEDLLOVERRIDES='mscoree,mshtml=' WINEDEBUG='-all,+seh' \
    /usr/bin/wine "$@"
}

printf 'Test directory: %s\n' "$root"
runwine regedit /S "$winroot\\startup.reg" >"$root/bootstrap.log" 2>&1

cd "$root"
status=0
runwine "$exe" "$winroot\\fixtureA.ftm" >"$root/tracker.log" 2>&1 || status=$?

printf '\nExit code: %s\nLog: %s/tracker.log\n' "$status" "$root"
tail -n 40 "$root/tracker.log"
exit "$status"
