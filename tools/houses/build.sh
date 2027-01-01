#!/usr/bin/env bash
# Offline workstation build. No downloader or background job is installed in the shop.
set -euo pipefail
export LC_ALL=C
source_file=$(realpath "$1")
out=$(realpath -m "$2")
snapshot=$3
root=$(cd "$(dirname "$0")"/../.. && pwd)
cd "$root"
mkdir -p "$out"
if [ ! -x "$out/extract" ] || [ tools/houses/extract.cpp -nt "$out/extract" ]; then
    c++ -std=c++17 -O3 -DNDEBUG tools/houses/extract.cpp -o "$out/extract" -pthread -lz
fi
"$out/extract" "$source_file" "$out/national" evidence
for suffix in areas tsv roads; do ln "$out/national.$suffix" "$out/ru.$suffix"; done
python3 tools/houses/evidence.py "$out" "$out/evidence" "$snapshot"
python3 tools/houses/join.py "$out/national" > "$out/locations.tsv"
bash tools/houses/names.sh "$out/locations.tsv" "$out/ru.dhs"
php -d memory_limit=512M tools/houses/index.php keys < "$out/locations.tsv" |
    sort --parallel=4 -S 512M -T "$out" -u > "$out/keys.tsv"
php tools/houses/index.php pack "$out/ru.dha" ru "$snapshot" < "$out/keys.tsv"
sha256sum "$source_file" "$out/ru.dha" "$out/ru.dhs"
