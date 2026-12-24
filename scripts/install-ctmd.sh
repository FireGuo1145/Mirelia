#!/usr/bin/env sh
# Mirelia CTMD (Compiler & Target Manager Distribution) Installer for macOS & Linux
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/FireGuo1145/Mirelia/main/scripts/install-ctmd.sh | sh
# Options:
#   CTMD_HOME=/custom/path   Install root (default: $HOME/.mirelia)
#   CTMD_VERSION=<tag>       Specific release tag (default: latest)
#   CTMD_NO_TOOLCHAIN=1      Install ctmd only without downloading the default toolchain

set -eu

REPO="FireGuo1145/Mirelia"
CTMD_HOME="${CTMD_HOME:-$HOME/.mirelia}"
BIN_DIR="${CTMD_HOME}/bin"

OS="$(uname -s)"
ARCH="$(uname -m)"

case "${OS}" in
  Darwin)
    case "${ARCH}" in
      arm64|aarch64) TARGET="aarch64-macos" ;;
      *) echo "[ctmd-install] Unsupported macOS architecture: ${ARCH}" >&2; exit 1 ;;
    esac
    ;;
  Linux)
    case "${ARCH}" in
      x86_64|amd64)  TARGET="x86_64-linux" ;;
      aarch64|arm64) TARGET="aarch64-linux" ;;
      *) echo "[ctmd-install] Unsupported Linux architecture: ${ARCH}" >&2; exit 1 ;;
    esac
    ;;
  *)
    echo "[ctmd-install] Unsupported OS: ${OS}. For Windows, use install-ctmd.ps1." >&2
    exit 1
    ;;
esac

if [ -n "${CTMD_VERSION:-}" ]; then
  TAG="${CTMD_VERSION}"
else
  echo "[ctmd-install] Resolving latest Mirelia release..."
  HTML="$(curl -fsSL "https://github.com/${REPO}/releases")"
  TAG="$(printf '%s\n' "${HTML}" | grep -oE '/releases/tag/dev-[^"<>/?]+' | head -n 1 | sed 's|/releases/tag/||')"
  if [ -z "${TAG}" ]; then
    TAG="$(printf '%s\n' "${HTML}" | grep -oE '/releases/tag/[^"<>/?]+' | head -n 1 | sed 's|/releases/tag/||')"
  fi
fi

if [ -z "${TAG}" ]; then
  echo "[ctmd-install] Error: could not resolve release tag." >&2
  exit 1
fi

URL="https://github.com/${REPO}/releases/download/${TAG}/ctmd-${TARGET}"
mkdir -p "${BIN_DIR}"

echo "[ctmd-install] Downloading ctmd (${TAG}) for ${TARGET}..."
curl -fSL "${URL}" -o "${BIN_DIR}/ctmd.tmp"
chmod +x "${BIN_DIR}/ctmd.tmp"
mv -f "${BIN_DIR}/ctmd.tmp" "${BIN_DIR}/ctmd"

echo "[ctmd-install] Installed ctmd -> ${BIN_DIR}/ctmd"
"${BIN_DIR}/ctmd" --version

if [ "${CTMD_NO_TOOLCHAIN:-0}" != "1" ]; then
  echo ""
  echo "[ctmd-install] Installing default Mirelia toolchain (${TAG})..."
  CTMD_HOME="${CTMD_HOME}" "${BIN_DIR}/ctmd" install "${TAG}"
fi

echo ""
echo "Mirelia is installed! Add this line to your shell profile (~/.zshrc or ~/.bashrc):"
echo "  export PATH=\"${BIN_DIR}:\$PATH\""
