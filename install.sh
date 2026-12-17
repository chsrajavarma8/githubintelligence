#!/usr/bin/env bash
# GitHub Intelligence installer for Linux (Debian/Ubuntu, Fedora/RHEL, Arch, openSUSE and derivatives).
#
#   curl -fsSL https://raw.githubusercontent.com/chsrajavarma8/githubintelligence/main/install.sh | bash
#
# Installs Git, Python 3.11+ (with venv) and libnotify through your package manager when they are missing (asks for
# sudo), uses Node.js 22+ if you have it or downloads an official Node.js build into the app folder (no sudo), then
# downloads the app to ~/github-intelligence (or updates it), installs its dependencies, builds the interface, adds an
# app-menu entry and a `github-intelligence` command, and starts it on http://127.0.0.1:8765.
# Running it again updates an existing install.
#
# Options (environment variables):
#   GHI_DIR=/opt/ghi       install somewhere else          GHI_NO_START=1   do not start after installing
#   GHI_BRANCH=main        branch or tag to install         GHI_SERVICE=1    also install a systemd user service
set -euo pipefail

REPO="https://github.com/chsrajavarma8/githubintelligence.git"
DIR="${GHI_DIR:-$HOME/github-intelligence}"
BRANCH="${GHI_BRANCH:-main}"
NODE_MAJOR=22

say()  { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
fail() { printf '\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

[ "$(uname -s)" = "Linux" ] || fail "This installer is for Linux. On Windows use install.ps1."
SUDO=""
if [ "$(id -u)" -ne 0 ]; then have sudo && SUDO="sudo"; fi

PM=""
for p in apt-get dnf yum pacman zypper; do if have "$p"; then PM="$p"; break; fi; done

pkg_install() {  # pkg_install <apt names> <dnf names> <pacman names> <zypper names>
  case "$PM" in
    apt-get) $SUDO apt-get update -qq && $SUDO DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $1 ;;
    dnf|yum) $SUDO "$PM" install -y -q $2 ;;
    pacman)  $SUDO pacman -Sy --noconfirm --needed $3 ;;
    zypper)  $SUDO zypper --non-interactive install $4 ;;
    *) fail "No supported package manager found. Install these yourself and run again: git, python3 (3.11+) with venv, libnotify." ;;
  esac
}

python_ok() {  # prints the first python >= 3.11 that can create a venv
  for c in python3.13 python3.12 python3.11 python3; do
    if have "$c" && "$c" -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
      echo "$c"; return 0
    fi
  done
  return 1
}

node_ok() {  # $1 = node binary
  [ -x "$(command -v "$1" 2>/dev/null)" ] || return 1
  "$1" -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>22||(a===22&&b>=12)?0:1)' 2>/dev/null
}

echo
printf '\033[1;33mGitHub Intelligence installer (Linux)\033[0m\n'
echo "Install folder: $DIR"
echo

# --- prerequisites --------------------------------------------------------------------
if ! have git || ! python_ok >/dev/null; then
  say "Installing Git and Python"
  pkg_install "git python3 python3-venv python3-pip" "git python3 python3-pip" "git python python-pip" "git python3 python3-pip"
fi
PY="$(python_ok)" || {
  # Older distributions ship Python < 3.11 as python3: try a newer versioned package.
  say "Python 3.11+ not found; trying a newer Python package"
  pkg_install "python3.12 python3.12-venv" "python3.12" "python" "python312" || true
  PY="$(python_ok)" || fail "Python 3.11 or newer is required. Install it (e.g. from your distribution or pyenv) and run again."
}
if ! have notify-send; then
  say "Installing libnotify for desktop notifications (optional)"
  pkg_install "libnotify-bin" "libnotify" "libnotify" "libnotify-tools" || echo "   (skipped: desktop notifications will be unavailable)"
fi

# --- download or update ---------------------------------------------------------------
if [ -d "$DIR/.git" ]; then
  say "Updating the existing install"
  git -C "$DIR" fetch --depth 1 origin "$BRANCH"
  git -C "$DIR" checkout -q "$BRANCH"
  git -C "$DIR" reset -q --hard "origin/$BRANCH"   # your data (backend/data, backend/.env) is git-ignored and kept
elif [ -e "$DIR" ]; then
  fail "$DIR exists but is not a GitHub Intelligence install. Remove it or set GHI_DIR to another folder."
else
  say "Downloading GitHub Intelligence"
  git clone --depth 1 --branch "$BRANCH" "$REPO" "$DIR"
fi
cd "$DIR"

# --- Node.js ----------------------------------------------------------------------------
NODE_DIR="$DIR/.node"
if node_ok node; then
  NODE_BIN="$(dirname "$(command -v node)")"
elif node_ok "$NODE_DIR/bin/node"; then
  NODE_BIN="$NODE_DIR/bin"
else
  case "$(uname -m)" in
    x86_64) ARCH=x64 ;; aarch64|arm64) ARCH=arm64 ;; armv7l) ARCH=armv7l ;;
    *) fail "No Node.js build for $(uname -m). Install Node.js $NODE_MAJOR+ yourself and run again." ;;
  esac
  say "Downloading Node.js $NODE_MAJOR LTS into $NODE_DIR (no system changes)"
  BASE="https://nodejs.org/dist/latest-v${NODE_MAJOR}.x"
  FILE="$(curl -fsSL "$BASE/SHASUMS256.txt" | awk -v a="linux-$ARCH.tar.xz" '$2 ~ a"$" {print $2; exit}')"
  [ -n "$FILE" ] || fail "Could not find a Node.js download for linux-$ARCH."
  TMP="$(mktemp -d)"
  curl -fsSL "$BASE/$FILE" -o "$TMP/$FILE"
  ( cd "$TMP" && curl -fsSL "$BASE/SHASUMS256.txt" | grep " $FILE\$" | sha256sum -c - >/dev/null ) || fail "Node.js download failed its checksum."
  rm -rf "$NODE_DIR" && mkdir -p "$NODE_DIR"
  tar -xJf "$TMP/$FILE" -C "$NODE_DIR" --strip-components=1
  rm -rf "$TMP"
  NODE_BIN="$NODE_DIR/bin"
fi
export PATH="$NODE_BIN:$PATH"
say "Using $("$PY" --version), Node $(node --version), $(git --version)"

# --- backend --------------------------------------------------------------------------
if [ ! -x backend/.venv/bin/python ]; then
  say "Creating the Python environment"
  "$PY" -m venv backend/.venv
fi
say "Installing Python packages"
backend/.venv/bin/python -m pip install -q --upgrade pip
backend/.venv/bin/python -m pip install -q -r backend/requirements.txt
[ -f backend/.env ] || cp backend/.env.example backend/.env
chmod 600 backend/.env

# --- frontend -------------------------------------------------------------------------
say "Installing and building the web interface"
( cd frontend && npm ci --no-audit --no-fund --loglevel=error && npm run build --silent )
chmod +x start.sh dev.sh install.sh

# --- launcher, menu entry, optional service ---------------------------------------------
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
cat > "$HOME/.local/bin/github-intelligence" <<EOF
#!/usr/bin/env bash
exec "$DIR/start.sh" "\$@"
EOF
chmod +x "$HOME/.local/bin/github-intelligence"
cat > "$HOME/.local/share/applications/github-intelligence.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GitHub Intelligence
Comment=Monitor and analyse your GitHub repositories
Exec=$DIR/start.sh
Terminal=true
Categories=Development;
EOF
say "Added the 'github-intelligence' command and an app-menu entry"

if [ "${GHI_SERVICE:-}" = "1" ] && have systemctl; then
  mkdir -p "$HOME/.config/systemd/user"
  cat > "$HOME/.config/systemd/user/github-intelligence.service" <<EOF
[Unit]
Description=GitHub Intelligence
After=network-online.target

[Service]
WorkingDirectory=$DIR/backend
ExecStart=$DIR/backend/.venv/bin/python -m app.main
Restart=on-failure

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now github-intelligence.service
  say "Installed and started the systemd user service (systemctl --user status github-intelligence)"
  GHI_NO_START=1
fi

echo
printf '\033[1;32mInstalled.\033[0m Start it any time with:  github-intelligence   (or %s/start.sh)\n' "$DIR"
echo "Then open http://127.0.0.1:8765 and paste your GitHub token and Gemini key in Settings."
echo "To update later, run the same install command again."
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Note: add ~/.local/bin to your PATH to use the github-intelligence command." ;; esac
echo
if [ -z "${GHI_NO_START:-}" ]; then exec ./start.sh; fi
