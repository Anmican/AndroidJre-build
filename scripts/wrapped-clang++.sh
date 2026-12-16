#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == "--version" ]]; then
  echo "${ANDROID_TARGET:-aarch64-linux-android}-g++ (GCC) 4.9 20140827 (prerelease)"
  echo "Copyright (C) 2014 Free Software Foundation, Inc."
  echo "This is free software; see the source for copying conditions.  There is NO"
  echo "warranty; not even for MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE."
  exit 0
fi

is_compile_only=0
args=()
for arg in "$@"; do
  case "$arg" in
    -fno-var-tracking-assignments|-fno-lifetime-dse) ;;
    -c|-S|-E|-M|-MM|-fsyntax-only|-dumpmachine|-dumpversion|-print-*)
      is_compile_only=1
      args+=("$arg")
      ;;
    *)
      args+=("$arg")
      ;;
  esac
done

if [[ "$is_compile_only" -eq 0 ]]; then
  # Match Android CMake's ANDROID_STL=c++_shared so libjvm.so/libtinyiconv do not pull in libc++_static.
  args+=(-nostdlib++ -lc++_shared)
fi

# Cache object compilation only, after filtering unsupported GCC flags.
compiler=("${ANDROID_REAL_CXX:?ANDROID_REAL_CXX is not set}")
for arg in "${args[@]}"; do
  if [[ "$arg" == -c ]] && command -v ccache >/dev/null; then
    compiler=(ccache "${compiler[@]}")
    break
  fi
done

exec "${compiler[@]}" -Wno-unknown-warning-option "${args[@]}"
