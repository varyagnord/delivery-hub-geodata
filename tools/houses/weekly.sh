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
    # Resolve latest once. A resumed transfer must never cross the daily snapshot rollover.
    pbf=$work/russia.osm.pbf
    remote=(curl -q --proto '=https' --proto-redir '=https' --fail --location --connect-timeout 20 --silent --show-error)
    probe=("${remote[@]}" --retry 2 --retry-connrefused --max-time 45 --retry-max-time 150)
    url=$("${probe[@]}" --head --output /dev/null --write-out '%{url_effective}' https://download.geofabrik.de/russia-latest.osm.pbf)
    if [[ ! "$url" =~ ^https://download\.geofabrik\.de/russia/russia-([0-9]{2})([0-9]{2})([0-9]{2})\.osm\.pbf$ ]]; then
        echo 'Unexpected Geofabrik snapshot URL' >&2
        exit 1
    fi
    snapshot="20${BASH_REMATCH[1]}-${BASH_REMATCH[2]}-${BASH_REMATCH[3]}"
    checksum=$("${probe[@]}" "$url.md5" | awk 'NR==1 {print $1}')
    [[ "$checksum" =~ ^[0-9a-f]{32}$ ]]
    deadline=$((SECONDS + 3600))
    for attempt in 1 2 3 4 5; do
        remaining=$((deadline - SECONDS))
        if ((remaining <= 0)); then echo 'Download time limit reached' >&2; exit 28; fi
        offset=0
        if [[ -f "$pbf" ]]; then offset=$(stat -c %s "$pbf"); fi
        echo "Geofabrik $snapshot attempt $attempt, offset $offset bytes, $remaining seconds remaining"
        if "${remote[@]}" --max-time "$remaining" --speed-time 180 --speed-limit 32768 \
            --continue-at - --remote-time -o "$pbf" --write-out 'PBF received %{size_download} bytes in %{time_total} s\n' "$url"; then
            break
        else
            rc=$?
        fi
        # A partial response is kept on the runner. Resume only transient transfer failures.
        case "$rc" in
            6|7|16|18|28|35|52|55|56|92) ;;
            *) exit "$rc" ;;
        esac
        if ((attempt == 5 || SECONDS + attempt * 5 >= deadline)); then exit "$rc"; fi
        sleep "$((attempt * 5))"
    done
fi
[[ "$checksum" =~ ^[0-9a-f]{32}$ && "$snapshot" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]
printf '%s  %s\n' "$checksum" "$pbf" | md5sum --check -
bash tools/houses/build.sh "$pbf" "$work" "$snapshot"
python3 tools/houses/check.py "$work"
printf '%s\n' "$snapshot" > "$work/snapshot"
