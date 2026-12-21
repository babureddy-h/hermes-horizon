#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

PATTERNS=(
  'Color\(0[xX]'
  'Color\.[A-Z][A-Za-z]+'
  '"#[0-9a-fA-F]{3,8}'
  '[0-9]+\.(dp|sp)([^A-Za-z0-9_]|$)'
  'CornerRadii\('
  'Typography\('
)

scan_tree() {
  local root="$1"
  shift
  local files=("$@")
  local hits=0

  if [[ "${#files[@]}" -eq 0 ]]; then
    return 0
  fi

  for file in "${files[@]}"; do
    [[ -f "$file" ]] || continue
    for pat in "${PATTERNS[@]}"; do
      local matched
      matched="$(grep -nE "$pat" "$file" || true)"
      if [[ -n "$matched" ]]; then
        while IFS= read -r line; do
          [[ -z "$line" ]] && continue
          local rel="${file#"$root"/}"
          echo "[theme-violation] ${rel}:${line} (pattern: ${pat})" >&2
          hits=$((hits + 1))
        done <<< "$matched"
      fi
    done
  done

  if [[ "$hits" -gt 0 ]]; then
    return 1
  fi
  return 0
}

run_check() {
  local files=()
  for base in "$REPO_ROOT/android/feature" "$REPO_ROOT/android/app"; do
    if [[ -d "$base" ]]; then
      while IFS= read -r -d '' kt_file; do
        files+=("$kt_file")
      done < <(find "$base" -type f -path "*/src/main/*.kt" \
        -not -path "*/test/*" \
        -not -path "*/androidTest/*" \
        -not -path "*/build/*" \
        -not -path "$REPO_ROOT/android/core/design/*" \
        -print0)
    fi
  done

  if ! scan_tree "$REPO_ROOT" "${files[@]+"${files[@]}"}"; then
    echo "ERROR: DC-1 theme token gate failed — hardcoded UI styling found outside core/design." >&2
    exit 1
  fi

  echo "DC-1 theme token check PASSED (${#files[@]} UI Kotlin file(s) clean)."
  exit 0
}

run_self_test() {
  local tmp_dir
  tmp_dir="$(mktemp -d "${TMPDIR:-/tmp}/horizon-theme-selftest.XXXXXX")"
  trap 'rm -rf "'"$tmp_dir"'"' EXIT

  local violation_file="$tmp_dir/Violation.kt"
  local clean_file="$tmp_dir/Clean.kt"

  cat > "$violation_file" <<'EOF'
package com.horizon.selftest

fun badStyling() {
    val rawHex = Color(0xFFFF0000)
    val named = Color.Red
    val hexString = "#ffffff"
    val fontSize = 12.sp
    val pad = 4.dp
    val radii = CornerRadii(8)
    val typo = Typography()
}
EOF

  cat > "$clean_file" <<'EOF'
package com.horizon.selftest

fun cleanStyling() {
    val bg = ThemeRegistry.colorScheme.background
    val pad = Spacing.lg
    val style = ThemeRegistry.typography.bodyLarge
}
EOF

  local violation_out
  if violation_out="$(scan_tree "$tmp_dir" "$violation_file" 2>&1)"; then
    echo "ERROR: theme token self-test failed — Violation.kt was NOT flagged by scan_tree." >&2
    exit 1
  fi

  for expected_marker in "0xFFFF0000" "Color.Red" "#ffffff" "12.sp" "4.dp" "CornerRadii(" "Typography("; do
    if [[ "$violation_out" != *"$expected_marker"* ]]; then
      echo "ERROR: theme token self-test missed expected violation '$expected_marker'. Output:" >&2
      echo "$violation_out" >&2
      exit 1
    fi
  done

  local clean_out
  if ! clean_out="$(scan_tree "$tmp_dir" "$clean_file" 2>&1)"; then
    echo "ERROR: theme token self-test failed — Clean.kt produced false-positive theme violations:" >&2
    echo "$clean_out" >&2
    exit 1
  fi

  echo "DC-1 theme token gate self-test PASSED."
  exit 0
}

case "${1:-}" in
  --check)
    run_check
    ;;
  --self-test)
    run_self_test
    ;;
  *)
    echo "Usage: $(basename "$0") --check | --self-test (DC-1 theme token hardcode gate)" >&2
    exit 2
    ;;
esac
