#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${SQUARE_REPO_URL:-https://github.com/gy212/square.git}"
RUN_INIT=0
EDITABLE=1
EXTRAS=""

usage() {
  cat <<'EOF'
Usage: install.sh [OPTIONS]

Install square-harness CLI (`square` / `harness`).
When run inside a local square repository checkout, installs locally (`pip install -e .`).
When piped remotely (e.g., `curl ... | bash`), installs from GitHub.

Options:
  --init           Run `square init` on the current directory after installing
  --no-editable    Install non-editably (`pip install .`) when in a local checkout
  --extras LIST    Comma-separated optional extras to install (e.g. yaml,dev)
  -h, --help       Show this help message and exit
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --init)
      RUN_INIT=1
      shift
      ;;
    --no-editable)
      EDITABLE=0
      shift
      ;;
    --extras)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        echo "Error: --extras requires a non-empty value." >&2
        exit 2
      fi
      EXTRAS="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: Unknown option '$1'. Use --help for usage." >&2
      exit 2
      ;;
  esac
done

PYTHON_BIN="${PYTHON_BIN:-}"
if [ -z "$PYTHON_BIN" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
  else
    echo "Error: Python 3.10+ is required, but neither 'python3' nor 'python' was found." >&2
    exit 1
  fi
fi

if ! "$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Error: Python >= 3.10 is required (found: $("$PYTHON_BIN" --version 2>&1))." >&2
  exit 1
fi

if ! "$PYTHON_BIN" -m pip --version >/dev/null 2>&1; then
  echo "Error: '$PYTHON_BIN -m pip' is not available." >&2
  echo "Create and activate a virtual environment, or install pip first:" >&2
  echo "  python3 -m venv ~/.venv-square && source ~/.venv-square/bin/activate" >&2
  echo "  # Debian/Ubuntu: sudo apt-get install -y python3-pip python3-venv" >&2
  exit 1
fi

is_square_repo() {
  local dir="$1"
  [ -f "${dir}/pyproject.toml" ] && grep -qE '^name[[:space:]]*=[[:space:]]*"square-harness"' "${dir}/pyproject.toml"
}

LOCAL_REPO=""
SCRIPT_PATH="${BASH_SOURCE[0]:-}"
if [ -n "$SCRIPT_PATH" ] && [ -f "$SCRIPT_PATH" ]; then
  SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
  if is_square_repo "$SCRIPT_DIR"; then
    LOCAL_REPO="$SCRIPT_DIR"
  fi
fi

if [ -z "$LOCAL_REPO" ] && is_square_repo "$PWD"; then
  LOCAL_REPO="$PWD"
fi

INSTALL_ARGS=()
if [ -n "$LOCAL_REPO" ]; then
  if [ "$EDITABLE" -eq 1 ]; then
    INSTALL_ARGS+=("-e")
  fi
  if [ -n "$EXTRAS" ]; then
    INSTALL_ARGS+=("${LOCAL_REPO}[${EXTRAS}]")
  else
    INSTALL_ARGS+=("${LOCAL_REPO}")
  fi
  echo "Installing square-harness from local repository: ${LOCAL_REPO}"
else
  if ! command -v git >/dev/null 2>&1; then
    echo "Error: 'git' is required to install square-harness from ${REPO_URL}." >&2
    exit 1
  fi
  if [ -n "$EXTRAS" ]; then
    INSTALL_ARGS+=("square-harness[${EXTRAS}] @ git+${REPO_URL}")
  else
    INSTALL_ARGS+=("git+${REPO_URL}")
  fi
  echo "Installing square-harness from ${REPO_URL}"
fi

in_virtualenv() {
  [ -n "${VIRTUAL_ENV:-}" ] || "$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.prefix != sys.base_prefix else 1)'
}

run_pip_install() {
  local log_file
  local rc
  log_file="$(mktemp)"
  if "$PYTHON_BIN" -m pip install "$@" >"$log_file" 2>&1; then
    cat "$log_file"
    rm -f "$log_file"
    return 0
  else
    rc=$?
  fi
  cat "$log_file" >&2
  if grep -qiE 'externally-managed-environment|PEP 668' "$log_file"; then
    rm -f "$log_file"
    return 68
  fi
  rm -f "$log_file"
  return "$rc"
}

set +e
run_pip_install "${INSTALL_ARGS[@]}"
INSTALL_RC=$?
set -e

if [ "$INSTALL_RC" -eq 68 ] && ! in_virtualenv; then
  echo "Detected PEP 668 externally-managed Python environment; retrying with --break-system-packages..." >&2
  if ! "$PYTHON_BIN" -m pip install --break-system-packages "${INSTALL_ARGS[@]}"; then
    echo "" >&2
    echo "Error: Installation failed even with --break-system-packages." >&2
    echo "Recommended: install inside a dedicated virtual environment:" >&2
    echo "  python3 -m venv ~/.venv-square" >&2
    echo "  source ~/.venv-square/bin/activate" >&2
    echo "  python3 -m pip install ${INSTALL_ARGS[*]}" >&2
    exit 1
  fi
elif [ "$INSTALL_RC" -ne 0 ]; then
  exit "$INSTALL_RC"
fi

SQUARE_BIN=""
ON_PATH=0
if command -v square >/dev/null 2>&1; then
  SQUARE_BIN="$(command -v square)"
  ON_PATH=1
else
  SCRIPTS_DIR="$("$PYTHON_BIN" -c 'import sysconfig; print(sysconfig.get_path("scripts"))' 2>/dev/null || true)"
  USER_BASE="$("$PYTHON_BIN" -m site --user-base 2>/dev/null || true)"
  for candidate in "${SCRIPTS_DIR}/square" "${USER_BASE}/bin/square" "${HOME}/.local/bin/square"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
      SQUARE_BIN="$candidate"
      break
    fi
  done
fi

echo ""
echo "square-harness installed successfully."
if [ "$ON_PATH" -eq 0 ] && [ -n "$SQUARE_BIN" ]; then
  BIN_DIR="$(dirname "$SQUARE_BIN")"
  echo "Note: '${SQUARE_BIN}' is not on your PATH."
  echo "Add it to your shell profile or run:"
  echo "  export PATH=\"${BIN_DIR}:\$PATH\""
fi

if [ "$RUN_INIT" -eq 1 ]; then
  echo "Initializing Square in ${PWD}..."
  "$PYTHON_BIN" -m harness.cli.entrypoint init "$PWD"
else
  echo "Next step: run 'square init' inside any project directory you want to configure."
fi
