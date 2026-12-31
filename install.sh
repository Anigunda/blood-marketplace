#!/bin/sh
# Blood Trio installer — macOS (arm64/x86_64) & Linux (x86_64/arm64)
# Supports building from local source (--from-source) or downloading
# checksum-verified GitHub Release binaries.
set -eu

REPO="${BLOOD_MARKETPLACE_REPO:-Anigunda/blood-marketplace}"
VERSION="${BLOOD_MARKETPLACE_VERSION:-latest}"
PREFIX="${BLOOD_MARKETPLACE_PREFIX:-$HOME/.local/bin}"
FROM_SOURCE=0
UNINSTALL=0
COMPONENTS="all"

usage() {
    cat <<'EOF'
Blood Trio Installer (bloodflow, bloodsheet, bloodframe)

Usage:
  sh install.sh [options] [all|bloodflow|bloodsheet|bloodframe]

Options:
  --from-source          Build locally with installed Blood 0.0.25 compiler
  --prefix <dir>         Install directory (default: ~/.local/bin)
  --version <tag>        Release tag to fetch (default: latest)
  --repo <owner/repo>    GitHub repository for release downloads
  --uninstall            Remove installed binaries from --prefix
  -h, --help             Show this help
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --from-source) FROM_SOURCE=1; shift ;;
        --prefix) PREFIX="$2"; shift 2 ;;
        --version) VERSION="$2"; shift 2 ;;
        --repo) REPO="$2"; shift 2 ;;
        --uninstall) UNINSTALL=1; shift ;;
        -h|--help) usage; exit 0 ;;
        all|bloodflow|bloodsheet|bloodframe) COMPONENTS="$1"; shift ;;
        *) echo "install.sh: unknown argument: $1" >&2; usage; exit 2 ;;
    esac
done

if [ "$COMPONENTS" = "all" ]; then
    TARGETS="bloodflow bloodsheet bloodframe"
else
    TARGETS="$COMPONENTS"
fi

if [ "$UNINSTALL" -eq 1 ]; then
    for bin in $TARGETS; do
        if [ -f "$PREFIX/$bin" ]; then
            rm -f "$PREFIX/$bin"
            echo "removed $PREFIX/$bin"
        fi
    done
    exit 0
fi

OS="$(uname -s | tr '[:upper:]' '[:lower:]')"
ARCH="$(uname -m)"
case "$OS" in
    darwin) OS_TAG="macos" ;;
    linux)  OS_TAG="linux" ;;
    *) echo "Unsupported OS: $OS" >&2; exit 1 ;;
esac
case "$ARCH" in
    arm64|aarch64) ARCH_TAG="arm64" ;;
    x86_64|amd64)  ARCH_TAG="x86_64" ;;
    *) echo "Unsupported architecture: $ARCH" >&2; exit 1 ;;
esac

sha256_file() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | awk '{print $1}'
    else
        echo "error: neither sha256sum nor shasum found" >&2
        exit 1
    fi
}

mkdir -p "$PREFIX"

if [ "$FROM_SOURCE" -eq 1 ]; then
    SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
    if ! command -v blood >/dev/null 2>&1; then
        echo "error: 'blood' compiler not found in PATH." >&2
        echo "Install Blood 0.0.25 first: curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh && sh install.sh" >&2
        exit 1
    fi
    for bin in $TARGETS; do
        echo "Building $bin from source ($OS_TAG-$ARCH_TAG)..."
        OPT="3"
        [ "$bin" = "bloodflow" ] && OPT="z"
        (
            cd "$SCRIPT_DIR/$bin"
            blood build --release --opt "$OPT" --lto full "${bin}.main" -o "$bin"
            strip "$bin" 2>/dev/null || true
            cp "$bin" "$PREFIX/$bin"
            chmod 0755 "$PREFIX/$bin"
        )
        echo "Installed $PREFIX/$bin"
    done
else
    TMPDIR="$(mktemp -d)"
    trap 'rm -rf "$TMPDIR"' EXIT
    if [ "$VERSION" = "latest" ]; then
        BASE_URL="https://github.com/${REPO}/releases/latest/download"
    else
        BASE_URL="https://github.com/${REPO}/releases/download/${VERSION}"
    fi
    ARCHIVE="blood-marketplace-${OS_TAG}-${ARCH_TAG}.tar.gz"
    echo "Downloading ${ARCHIVE} from ${BASE_URL}..."
    curl -fsSL "${BASE_URL}/${ARCHIVE}" -o "$TMPDIR/${ARCHIVE}"
    curl -fsSL "${BASE_URL}/SHA256SUMS.txt" -o "$TMPDIR/SHA256SUMS.txt"
    EXPECTED="$(grep " ${ARCHIVE}\$" "$TMPDIR/SHA256SUMS.txt" | awk '{print $1}')"
    if [ -z "$EXPECTED" ]; then
        echo "error: ${ARCHIVE} missing from SHA256SUMS.txt" >&2
        exit 1
    fi
    ACTUAL="$(sha256_file "$TMPDIR/${ARCHIVE}")"
    if [ "$EXPECTED" != "$ACTUAL" ]; then
        echo "error: SHA-256 checksum mismatch for ${ARCHIVE}" >&2
        echo "  expected: $EXPECTED" >&2
        echo "  actual:   $ACTUAL" >&2
        exit 1
    fi
    echo "SHA-256 verified: $ACTUAL"
    tar -xzf "$TMPDIR/${ARCHIVE}" -C "$TMPDIR"
    for bin in $TARGETS; do
        cp "$TMPDIR/$bin" "$PREFIX/$bin"
        chmod 0755 "$PREFIX/$bin"
        echo "Installed $PREFIX/$bin"
    done
fi

case ":$PATH:" in
    *":$PREFIX:"*) ;;
    *)
        echo ""
        echo "Add $PREFIX to your PATH:"
        echo "  export PATH=\"$PREFIX:\$PATH\""
        ;;
esac
