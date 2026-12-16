#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == "--version" ]]; then
  echo "${ANDROID_TARGET:-aarch64-linux-android}-gcc (GCC) 4.9 20140827 (prerelease)"
  echo "Copyright (C) 2014 Free Software Foundation, Inc."
  echo "This is free software; see the source for copying conditions.  There is NO"
  echo "warranty; not even for MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE."
  exit 0
fi

args=()
for arg in "$@"; do
  case "$arg" in
    -fno-var-tracking-assignments|-fno-lifetime-dse) ;;
    *) args+=("$arg") ;;
  esac
done

# Cache object compilation only, after filtering unsupported GCC flags.
compiler=("${ANDROID_REAL_CC:?ANDROID_REAL_CC is not set}")
for arg in "${args[@]}"; do
  if [[ "$arg" == -c ]] && command -v ccache >/dev/null; then
    compiler=(ccache "${compiler[@]}")
    break
  fi
done

exec "${compiler[@]}" -Wno-unknown-warning-option "${args[@]}"
