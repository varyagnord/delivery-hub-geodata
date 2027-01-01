#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C
cut -f1,2,4,5 "$1" | sort --parallel=4 -S 512M -T "$(dirname "$2")" | uniq -c |
    php -d memory_limit=512M "$(dirname "$0")/names.php" "$2"
