#!/usr/bin/env bash
# Run from the repository root in an empty working directory outside the source tree.
set -euo pipefail
export LC_ALL=C
work=$(realpath -m "$1")
mkdir -p "$work"
if [[ -n "$(find "$work" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then echo "Use a fresh directory" >&2; exit 1; fi
if [[ -n "${SOURCE_PBF:-}" ]]; then
    pbf=$(realpath "$SOURCE_PBF")
    snapshot=$SOURCE_DATE
    checksum=$SOURCE_MD5
else
    url=https://download.geofabrik.de/russia-latest.osm.pbf
    pbf=$work/russia.osm.pbf
    fetch=(curl -q --proto '=https' --proto-redir '=https' --fail --location --retry 2 --retry-connrefused --connect-timeout 20 --silent --show-error)
    checksum=$("${fetch[@]}" --max-time 45 --retry-max-time 150 "$url.md5" | awk 'NR==1 {print $1}')
    # On a slow hosted runner, release the job early for the scheduled local fallback.
    speed=32768
    if [[ "${GITHUB_ACTIONS:-}" == true ]]; then speed=1050000; fi
    "${fetch[@]}" --max-time 3600 --retry-max-time 100 --speed-time 120 --speed-limit "$speed" \
        --remote-time -o "$pbf" --write-out 'PBF received %{size_download} bytes in %{time_total} s\n' "$url"
    snapshot=$(date -u -r "$pbf" +%F)
fi
[[ "$checksum" =~ ^[0-9a-f]{32}$ && "$snapshot" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]
printf '%s  %s\n' "$checksum" "$pbf" | md5sum --check -
bash tools/houses/build.sh "$pbf" "$work" "$snapshot"
python3 tools/houses/check.py "$work"
printf '%s\n' "$snapshot" > "$work/snapshot"
