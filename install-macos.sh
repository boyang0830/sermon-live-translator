#!/usr/bin/env bash
# Zero-dependency one-line macOS installer for Sermon Live Translator (Apple Silicon & Intel)
# Usage (paste into macOS Terminal):
#   curl -fsSL https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/install-macos.sh | bash
#
# Optional env flags:
#   INSTALL_VIRTUAL_AUDIO=1|0   (default: prompt [Y/n] to auto-install BlackHole 2ch)
#   AUTO_LAUNCH=1|0             (default: prompt [Y/n] to launch immediately after install)

set -euo pipefail

REPO_URL="https://github.com/boyang0830/sermon-live-translator.git"
ZIP_URL="https://github.com/boyang0830/sermon-live-translator/archive/refs/heads/main.zip"
INSTALL_DIR="${HOME}/sermon-live-translator"
ARCH="$(uname -m)"

echo ""
echo "============================================================"
echo "  Sermon Live Translator - macOS Zero-Config Installer ($ARCH)"
echo "============================================================"
echo ""

prompt_yes_no() {
  local question="$1"
  local default_ans="${2:-Y}"
  local reply=""
  if [ -r /dev/tty ]; then
    printf "%s " "$question" > /dev/tty
    IFS= read -r reply < /dev/tty || reply=""
  else
    reply="$default_ans"
  fi
  reply="${reply:-$default_ans}"
  case "$reply" in
    [Yy]|[Yy][Ee][Ss]) return 0 ;;
    *) return 1 ;;
  esac
}

find_uv() {
  local candidates=(
    "$(command -v uv 2>/dev/null || true)"
    "${HOME}/.local/bin/uv"
    "${HOME}/.cargo/bin/uv"
    "/opt/homebrew/bin/uv"
    "/usr/local/bin/uv"
  )
  for bin in "${candidates[@]}"; do
    if [ -n "$bin" ] && [ -x "$bin" ]; then
      echo "$bin"
      return 0
    fi
  done
  return 1
}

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

has_blackhole() {
  if [ -d "/Library/Audio/Plug-Ins/HAL/BlackHole2ch.driver" ] || [ -d "/Library/Audio/Plug-Ins/HAL/BlackHole16ch.driver" ]; then
    return 0
  fi
  if system_profiler SPAudioDataType 2>/dev/null | grep -qi "BlackHole"; then
    return 0
  fi
  return 1
}

# 1. Install standalone uv (manages portable Python 3.12 automatically without Homebrew/Xcode CLT)
echo "[1/6] Setting up uv portable Python runtime manager..."
UV_BIN="$(find_uv || true)"
if [ -z "$UV_BIN" ]; then
  echo "  Downloading standalone uv..."
  if curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=0 sh >/dev/null 2>&1; then
    export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:${PATH}"
    UV_BIN="$(find_uv || true)"
  fi
fi

if [ -n "$UV_BIN" ]; then
  echo "  Ready: $UV_BIN ($("$UV_BIN" --version))"
else
  echo "  uv unavailable; checking system Python 3.11+ fallback..."
  PY_BIN="$(find_real_python || true)"
  if [ -z "$PY_BIN" ]; then
    echo "ERROR: Could not install uv or find Python 3.11+."
    echo "Please check your internet connection or install Python 3.12 from https://www.python.org/downloads/"
    exit 1
  fi
  echo "  Fallback Python: $PY_BIN ($("$PY_BIN" --version))"
fi

# 2. Download or update project files (zero Xcode CLT popup on brand-new Macs)
echo "[2/6] Downloading Sermon Live Translator to ${INSTALL_DIR} ..."
HAS_REAL_GIT=0
if [ -x "/opt/homebrew/bin/git" ] || [ -x "/usr/local/bin/git" ]; then
  HAS_REAL_GIT=1
elif command -v git >/dev/null 2>&1 && xcode-select -p >/dev/null 2>&1; then
  HAS_REAL_GIT=1
fi

if [ "$HAS_REAL_GIT" -eq 1 ]; then
  if [ -d "${INSTALL_DIR}/.git" ]; then
    echo "  Existing repo detected, pulling latest updates..."
    git -C "$INSTALL_DIR" pull --ff-only || HAS_REAL_GIT=0
  elif [ ! -d "$INSTALL_DIR" ]; then
    git clone "$REPO_URL" "$INSTALL_DIR" || HAS_REAL_GIT=0
  else
    echo "  Updating existing non-git folder from GitHub ZIP..."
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
  rsync -a --exclude='.env' --exclude='.venv' --exclude='logs' --exclude='.git' \
    "${TMP_DIR}/sermon-live-translator-main/" "${INSTALL_DIR}/"
  rm -rf "$TMP_ZIP" "$TMP_DIR"
fi
chmod +x "${INSTALL_DIR}/start.sh"
echo "  Project files ready."

# 3. Provision isolated Python 3.12 virtual environment & dependencies
echo "[3/6] Provisioning Python 3.12 environment and installing dependencies..."
cd "$INSTALL_DIR"
if [ -n "${UV_BIN:-}" ]; then
  if [ ! -x ".venv/bin/python" ]; then
    "$UV_BIN" venv --python 3.12 .venv
  fi
  "$UV_BIN" pip install --python .venv/bin/python -r requirements.txt
else
  if [ ! -x ".venv/bin/python" ]; then
    "$PY_BIN" -m venv .venv
  fi
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

if [ ! -f ".env" ]; then
  cp .env.example .env
fi
echo "  Python environment ready."

# 4. Install matching cloudflared binary into .venv/bin for one-click 5G public tunnel
echo "[4/6] Installing Cloudflare 5G Tunnel binary (cloudflared)..."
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

# 5. Auto-detect and optionally auto-install BlackHole 2ch virtual audio driver
echo "[5/6] Checking virtual audio driver (BlackHole 2ch)..."
if has_blackhole; then
  echo "  BlackHole virtual audio driver is already installed."
else
  WANT_VA=0
  if [ "${INSTALL_VIRTUAL_AUDIO:-}" = "1" ]; then
    WANT_VA=1
  elif [ "${INSTALL_VIRTUAL_AUDIO:-}" = "0" ]; then
    WANT_VA=0
  else
    echo "  BlackHole 2ch not detected (needed only if looping YouTube/Zoom audio on this Mac;"
    echo "  USB mixer/microphone direct input works even without it)."
    if prompt_yes_no "  Auto-install BlackHole 2ch virtual audio driver now? (asks Mac password once) [Y/n]" "Y"; then
      WANT_VA=1
    fi
  fi

  if [ "$WANT_VA" -eq 1 ]; then
    BH_INSTALLED=0
    if command -v brew >/dev/null 2>&1; then
      echo "  Installing BlackHole 2ch via Homebrew..."
      if [ -r /dev/tty ]; then
        if brew install --cask blackhole-2ch < /dev/tty; then
          BH_INSTALLED=1
        fi
      else
        if brew install --cask blackhole-2ch; then
          BH_INSTALLED=1
        fi
      fi
    fi

    if [ "$BH_INSTALLED" -eq 0 ]; then
      echo "  Resolving latest official BlackHole 2ch .pkg..."
      BH_URL="$(.venv/bin/python -c '
import json, urllib.request
fallback = "https://github.com/ExistentialAudio/BlackHole/releases/download/v0.7.1/BlackHole2ch-0.7.1.pkg"
try:
    with urllib.request.urlopen("https://formulae.brew.sh/api/cask/blackhole-2ch.json", timeout=8) as r:
        data = json.loads(r.read().decode("utf-8"))
        url = data.get("url") or fallback
        print(url)
except Exception:
    print(fallback)
' 2>/dev/null || echo "https://github.com/ExistentialAudio/BlackHole/releases/download/v0.7.1/BlackHole2ch-0.7.1.pkg")"
      BH_PKG="/tmp/BlackHole2ch-installer.pkg"
      echo "  Downloading: $BH_URL"
      if curl -fsSL "$BH_URL" -o "$BH_PKG"; then
        echo "  Installing BlackHole 2ch (please enter your Mac login password if prompted)..."
        if [ -r /dev/tty ]; then
          if sudo installer -pkg "$BH_PKG" -target / < /dev/tty; then
            sudo killall -9 coreaudiod < /dev/tty >/dev/null 2>&1 || true
            BH_INSTALLED=1
          fi
        else
          if sudo -n installer -pkg "$BH_PKG" -target /; then
            sudo -n killall -9 coreaudiod >/dev/null 2>&1 || true
            BH_INSTALLED=1
          fi
        fi
        rm -f "$BH_PKG"
      fi
    fi

    if [ "$BH_INSTALLED" -eq 1 ] || has_blackhole; then
      echo "  BlackHole 2ch installed and CoreAudio refreshed (no reboot needed!)."
    else
      echo "  Skipped/failed automatic BlackHole install. You can install it anytime from:"
      echo "    https://existential.audio/blackhole/"
    fi
  else
    echo "  Skipped BlackHole 2ch installation."
  fi
fi

# 6. Create native macOS Desktop .app launcher with custom church logo icon
echo "[6/6] Creating Desktop app launcher with custom icon..."
CMD_HELPER="${INSTALL_DIR}/start-desktop.command"
cat > "$CMD_HELPER" <<EOF
#!/usr/bin/env bash
cd "${INSTALL_DIR}"
AUTO_OPEN=1 exec bash ./start.sh
EOF
chmod +x "$CMD_HELPER"

APP_BUNDLE="${HOME}/Desktop/Sermon Live Translator.app"
LEGACY_CMD="${HOME}/Desktop/Sermon Live Translator.command"
rm -rf "$APP_BUNDLE" "$LEGACY_CMD"
mkdir -p "${APP_BUNDLE}/Contents/MacOS" "${APP_BUNDLE}/Contents/Resources"

cat > "${APP_BUNDLE}/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>Sermon Live Translator</string>
  <key>CFBundleDisplayName</key>
  <string>Sermon Live Translator</string>
  <key>CFBundleIdentifier</key>
  <string>org.church.sermon-live-translator</string>
  <key>CFBundleVersion</key>
  <string>1.0</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>launcher</string>
  <key>CFBundleIconFile</key>
  <string>app-icon</string>
  <key>LSMinimumSystemVersion</key>
  <string>11.0</string>
</dict>
</plist>
PLIST

if [ -f "${INSTALL_DIR}/static/app-icon.icns" ]; then
  cp "${INSTALL_DIR}/static/app-icon.icns" "${APP_BUNDLE}/Contents/Resources/app-icon.icns"
fi

cat > "${APP_BUNDLE}/Contents/MacOS/launcher" <<EOF
#!/usr/bin/env bash
exec open -a Terminal "${CMD_HELPER}"
EOF
chmod +x "${APP_BUNDLE}/Contents/MacOS/launcher"
touch "$APP_BUNDLE"
echo "  Desktop app created: ${APP_BUNDLE}"

echo ""
echo "============================================================"
echo "  Installation Complete!"
echo "  Install folder: ${INSTALL_DIR}"
echo "  Next steps:"
echo "    1. Double-click 'Sermon Live Translator' on your Desktop"
echo "    2. Enter your DASHSCOPE_API_KEY / GEMINI_API_KEY in the web UI"
echo "============================================================"
echo ""

SHOULD_LAUNCH=0
if [ "${AUTO_LAUNCH:-}" = "1" ]; then
  SHOULD_LAUNCH=1
elif [ "${AUTO_LAUNCH:-}" = "0" ]; then
  SHOULD_LAUNCH=0
elif [ -r /dev/tty ]; then
  if prompt_yes_no "Launch Sermon Live Translator now and open the console in your browser? [Y/n]" "Y"; then
    SHOULD_LAUNCH=1
  fi
fi

if [ "$SHOULD_LAUNCH" -eq 1 ] && command -v open >/dev/null 2>&1; then
  echo "Launching Sermon Live Translator..."
  open "$APP_BUNDLE"
fi
