#!/usr/bin/env bash
# One-line macOS uninstaller for Sermon Live Translator
# Usage (paste into macOS Terminal):
#   curl -fsSL https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/uninstall-macos.sh | bash
#
# Optional env flags:
#   CONFIRM_UNINSTALL=1        (skip initial confirmation prompt)
#   REMOVE_VIRTUAL_AUDIO=1|0   (default: prompt [y/N] to remove BlackHole 2ch)

set -euo pipefail

INSTALL_DIR="${HOME}/sermon-live-translator"
APP_BUNDLE="${HOME}/Desktop/Sermon Live Translator.app"
LAUNCHER="${HOME}/Desktop/Sermon Live Translator.command"

echo ""
echo "============================================================"
echo "  Sermon Live Translator - macOS One-Click Uninstaller"
echo "============================================================"
echo ""

prompt_yes_no() {
  local question="$1"
  local default_ans="${2:-N}"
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

echo "This will remove:"
echo "  - App folder:      ${INSTALL_DIR} (including .venv, .env, logs)"
echo "  - Desktop icon:    ${APP_BUNDLE}"
echo ""

if [ "${CONFIRM_UNINSTALL:-}" != "1" ]; then
  if ! prompt_yes_no "Continue uninstalling Sermon Live Translator? [y/N]" "N"; then
    echo "Uninstall canceled."
    exit 0
  fi
fi

# 1. Stop any running processes launched from INSTALL_DIR
echo "[1/4] Stopping running Sermon Live Translator processes (if any)..."
pkill -f "${INSTALL_DIR}/.venv/bin/uvicorn" >/dev/null 2>&1 || true
pkill -f "${INSTALL_DIR}/.venv/bin/cloudflared" >/dev/null 2>&1 || true
pkill -f "${INSTALL_DIR}/start.sh" >/dev/null 2>&1 || true
sleep 0.5
echo "  Done."

# 2. Remove Desktop launcher (.app and legacy .command)
echo "[2/4] Removing Desktop launcher..."
REMOVED_ANY=0
if [ -d "$APP_BUNDLE" ]; then
  rm -rf "$APP_BUNDLE"
  echo "  Removed: ${APP_BUNDLE}"
  REMOVED_ANY=1
fi
if [ -f "$LAUNCHER" ]; then
  rm -f "$LAUNCHER"
  echo "  Removed: ${LAUNCHER}"
  REMOVED_ANY=1
fi
if [ "$REMOVED_ANY" -eq 0 ]; then
  echo "  Not found (already removed)."
fi

# 3. Remove installation directory
echo "[3/4] Removing installation directory..."
if [ -d "$INSTALL_DIR" ]; then
  rm -rf "$INSTALL_DIR"
  echo "  Removed: ${INSTALL_DIR}"
else
  echo "  Not found (already removed)."
fi

# 4. Optionally uninstall BlackHole 2ch virtual audio driver
echo "[4/4] Checking virtual audio driver (BlackHole 2ch)..."
if [ -d "/Library/Audio/Plug-Ins/HAL/BlackHole2ch.driver" ]; then
  REMOVE_BH=0
  if [ "${REMOVE_VIRTUAL_AUDIO:-}" = "1" ]; then
    REMOVE_BH=1
  elif [ "${REMOVE_VIRTUAL_AUDIO:-}" = "0" ]; then
    REMOVE_BH=0
  else
    if prompt_yes_no "  Also uninstall BlackHole 2ch virtual audio driver? (asks Mac password once) [y/N]" "N"; then
      REMOVE_BH=1
    fi
  fi

  if [ "$REMOVE_BH" -eq 1 ]; then
    if command -v brew >/dev/null 2>&1 && brew list --cask blackhole-2ch >/dev/null 2>&1; then
      echo "  Uninstalling BlackHole 2ch via Homebrew..."
      if [ -r /dev/tty ]; then
        brew uninstall --cask blackhole-2ch < /dev/tty || true
      else
        brew uninstall --cask blackhole-2ch || true
      fi
    fi
    if [ -d "/Library/Audio/Plug-Ins/HAL/BlackHole2ch.driver" ]; then
      echo "  Removing BlackHole2ch.driver (please enter your Mac login password if prompted)..."
      if [ -r /dev/tty ]; then
        sudo rm -rf "/Library/Audio/Plug-Ins/HAL/BlackHole2ch.driver" < /dev/tty
        sudo pkgutil --forget audio.existential.blackhole.2ch.driver < /dev/tty >/dev/null 2>&1 || true
        sudo killall -9 coreaudiod < /dev/tty >/dev/null 2>&1 || true
      else
        sudo -n rm -rf "/Library/Audio/Plug-Ins/HAL/BlackHole2ch.driver" || true
        sudo -n pkgutil --forget audio.existential.blackhole.2ch.driver >/dev/null 2>&1 || true
        sudo -n killall -9 coreaudiod >/dev/null 2>&1 || true
      fi
    fi
    echo "  BlackHole 2ch removed and CoreAudio refreshed."
  else
    echo "  Kept BlackHole 2ch installed."
  fi
else
  echo "  BlackHole 2ch not installed."
fi

echo ""
echo "============================================================"
echo "  Uninstall Complete!"
echo "  (Note: Browser localStorage settings clear automatically if you clear site data for localhost:8765.)"
echo "============================================================"
echo ""
