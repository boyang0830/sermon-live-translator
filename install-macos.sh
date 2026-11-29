#!/usr/bin/env bash
# One-line macOS installer for Sermon Live Translator (Apple Silicon & Intel)
# Usage (paste into macOS Terminal):
#   curl -fsSL https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/install-macos.sh | bash

set -euo pipefail

REPO_URL="https://github.com/boyang0830/sermon-live-translator.git"
ZIP_URL="https://github.com/boyang0830/sermon-live-translator/archive/refs/heads/main.zip"
INSTALL_DIR="${HOME}/sermon-live-translator"
ARCH="$(uname -m)"

echo ""
echo "============================================================"
echo "  Sermon Live Translator - macOS One-Click Installer ($ARCH)"
echo "============================================================"
echo ""

find_real_python() {
  local candidates=(
    "$(command -v python3.13 2>/dev/null || true)"
    "$(command -v python3.12 2>/dev/null || true)"
    "$(command -v python3.11 2>/dev/null || true)"
    "/opt/homebrew/bin/python3"
    "/usr/local/bin/python3"
    "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3"
    "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3"
    "${HOME}/anaconda3/bin/python3"
    "${HOME}/miniconda3/bin/python3"
    "$(command -v python3 2>/dev/null || true)"
  )
  for py in "${candidates[@]}"; do
    if [ -n "$py" ] && [ -x "$py" ]; then
      # Skip Apple's /usr/bin/python3 stub if Command Line Tools are not installed
      if [ "$py" = "/usr/bin/python3" ] && ! xcode-select -p >/dev/null 2>&1; then
        continue
      fi
      if "$py" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
        echo "$py"
        return 0
      fi
    fi
  done
  return 1
}

# 1. Ensure Python 3.11+ is installed
echo "[1/5] Checking Python 3.11+ ..."
PY_BIN="$(find_real_python || true)"
if [ -z "$PY_BIN" ]; then
  if [ "$ARCH" = "arm64" ] && command -v brew >/dev/null 2>&1; then
    echo "  Installing Python 3.12 via Homebrew..."
    brew install python@3.12
    PY_BIN="$(find_real_python || true)"
  fi
fi

if [ -z "$PY_BIN" ]; then
  echo "  Python 3.11+ not found. Downloading official macOS Python 3.12 installer..."
  PY_PKG="/tmp/python-3.12.8-macos11.pkg"
  curl -fsSL "https://www.python.org/ftp/python/3.12.8/python-3.12.8-macos11.pkg" -o "$PY_PKG"
  open "$PY_PKG"
  echo ""
  echo "Please finish the macOS Python 3.12 installer window that just opened,"
  echo "then re-run this exact one-line install command!"
  exit 1
fi
echo "  Found Python: $PY_BIN ($("$PY_BIN" --version))"

# 2. Clone or download repository (avoids triggering Apple CLT popup on brand-new Macs)
echo "[2/5] Downloading Sermon Live Translator to ${INSTALL_DIR} ..."
HAS_REAL_GIT=0
if [ -x "/opt/homebrew/bin/git" ] || [ -x "/usr/local/bin/git" ]; then
  HAS_REAL_GIT=1
elif command -v git >/dev/null 2>&1 && xcode-select -p >/dev/null 2>&1; then
  HAS_REAL_GIT=1
fi

if [ "$HAS_REAL_GIT" -eq 1 ]; then
  if [ -d "${INSTALL_DIR}/.git" ]; then
    echo "  Existing repo detected, pulling latest updates..."
    git -C "$INSTALL_DIR" pull --ff-only
  elif [ ! -d "$INSTALL_DIR" ]; then
    git clone "$REPO_URL" "$INSTALL_DIR"
  else
    echo "  Directory ${INSTALL_DIR} exists (non-git), updating files from GitHub ZIP..."
    HAS_REAL_GIT=0
  fi
fi

if [ "$HAS_REAL_GIT" -eq 0 ]; then
  TMP_ZIP="/tmp/sermon-live-translator.zip"
  TMP_DIR="/tmp/sermon-live-translator-extract"
  rm -rf "$TMP_ZIP" "$TMP_DIR"
  curl -fsSL "$ZIP_URL" -o "$TMP_ZIP"
  unzip -q "$TMP_ZIP" -d "$TMP_DIR"
  mkdir -p "$INSTALL_DIR"
  # Copy updated files without overwriting existing local .env or logs/
  rsync -a --exclude='.env' --exclude='.venv' --exclude='logs' "${TMP_DIR}/sermon-live-translator-main/" "${INSTALL_DIR}/"
  rm -rf "$TMP_ZIP" "$TMP_DIR"
fi
chmod +x "${INSTALL_DIR}/start.sh"
echo "  Project files ready."

# 3. Create .venv and install Python dependencies
echo "[3/5] Creating virtual environment and installing Python dependencies..."
cd "$INSTALL_DIR"
if [ ! -x ".venv/bin/python" ]; then
  "$PY_BIN" -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

if [ ! -f ".env" ]; then
  cp .env.example .env
fi
echo "  Python dependencies installed."

# 4. Install matching cloudflared binary into .venv/bin for one-click 5G public tunnel
echo "[4/5] Installing Cloudflare 5G Tunnel binary (cloudflared)..."
CF_BIN="${INSTALL_DIR}/.venv/bin/cloudflared"
if [ ! -x "$CF_BIN" ]; then
  if [ "$ARCH" = "arm64" ]; then
    CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-darwin-arm64.tgz"
  else
    CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-darwin-amd64.tgz"
  fi
  CF_TGZ="/tmp/cloudflared-darwin.tgz"
  if curl -fsSL "$CF_URL" -o "$CF_TGZ"; then
    tar -xzf "$CF_TGZ" -C "${INSTALL_DIR}/.venv/bin"
    chmod +x "$CF_BIN"
    rm -f "$CF_TGZ"
    echo "  Installed cloudflared -> $CF_BIN"
  else
    echo "  Optional cloudflared download failed (LAN Wi-Fi and localhost.run fallback still work)."
  fi
else
  echo "  cloudflared already installed."
fi

# 5. Create double-clickable macOS Desktop launcher
echo "[5/5] Creating Desktop launcher..."
LAUNCHER="${HOME}/Desktop/Sermon Live Translator.command"
cat > "$LAUNCHER" <<EOF
#!/usr/bin/env bash
cd "${INSTALL_DIR}"
AUTO_OPEN=1 exec ./start.sh
EOF
chmod +x "$LAUNCHER"
echo "  Desktop launcher created: ${LAUNCHER}"

echo ""
echo "============================================================"
echo "  Installation Complete!"
echo "  Install folder: ${INSTALL_DIR}"
echo "  Next steps:"
echo "    1. Double-click 'Sermon Live Translator.command' on your Desktop"
echo "    2. Enter your DASHSCOPE_API_KEY / GEMINI_API_KEY in the web UI"
echo "    3. For YouTube/Zoom audio loopback on Mac, install BlackHole 2ch:"
echo "       https://existential.audio/blackhole/"
echo "============================================================"
echo ""
