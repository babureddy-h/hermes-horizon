#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOOKS_DIR="$REPO_ROOT/.githooks"

mkdir -p "$HOOKS_DIR"
cat > "$HOOKS_DIR/pre-commit" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec bash "$REPO_ROOT/scripts/check-tests-immutable.sh" --staged
EOF

chmod +x "$HOOKS_DIR/pre-commit"
git -C "$REPO_ROOT" config core.hooksPath .githooks
echo "Configured git core.hooksPath -> .githooks (pre-commit immutable tests/ guard active)."
