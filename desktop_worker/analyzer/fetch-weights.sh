#!/usr/bin/env bash
# Fetch the detection weights, and the optional sound model.
#
# detect-2.0.pt is yolo26s trained on BDD100K (driving footage), from Hugging Face
# shravanda/yolo26-bdd100k. Unlike the
# COCO yolov8n.pt it replaced, ultralytics will NOT download this on demand --
# it is not one of the well-known checkpoints -- so every host that runs the
# analyzer needs this script run once. detection.py raises a clear error rather
# than falling back if the file is missing.
#
# Weights are gitignored (see .gitignore: desktop_worker/analyzer/*.pt), which
# is why this fetches rather than the repo carrying a 20 MB binary.
#
# Licence note: BDD100K is non-commercial (research/education). A model trained
# on it inherits that. Fine for CaughtOnDash today; revisit before any
# commercial use.
#
# sounds-mn10-as.pt is mn10_as from EfficientAT (MIT,
# github.com/fschmid56/EfficientAT), which names sounds such as a siren. It is
# optional: without it the analysis runs and names no sounds, so a failed
# download is a warning here and not an error.
set -euo pipefail

# Land next to this script (== next to detection.py), not in the caller's cwd.
DEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

checksum_of() {
    if command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | awk '{print $1}'
    else
        sha256sum "$1" | awk '{print $1}'
    fi
}

# fetch <file name> <url> <sha256>
#
# Every step returns its own failure: `set -e` does not apply inside a function
# that is called as a condition.
fetch() {
    local dest="${DEST_DIR}/$1" tmp="${DEST_DIR}/$1.partial" actual
    if [ -f "$dest" ] && [ "$(checksum_of "$dest")" = "$3" ]; then
        echo "$1 already present and verified."
        return 0
    fi

    echo "Downloading $1 (~20 MB)..."
    # Download to a temporary name so an interrupted run cannot leave a truncated
    # file that looks valid enough for the analyzer to load.
    trap 'rm -f "${DEST_DIR}"/*.pt.partial' EXIT
    curl -fL --retry 3 --progress-bar -o "$tmp" "$2" || return 1

    actual="$(checksum_of "$tmp")"
    if [ "$actual" != "$3" ]; then
        echo "Checksum mismatch -- refusing to install $1." >&2
        echo "  expected $3" >&2
        echo "  actual   $actual" >&2
        return 1
    fi

    mv "$tmp" "$dest" || return 1
    echo "Installed $dest"
}

fetch detect-2.0.pt \
    'https://huggingface.co/shravanda/yolo26-bdd100k/resolve/main/yolo26-bdd100k.pt' \
    'cb4868fa302584fedd95b0f08ef5555ae8f16999f6dcd38c18172f68846fd07e' || exit 1

fetch sounds-mn10-as.pt \
    'https://github.com/fschmid56/EfficientAT/releases/download/v0.0.1/mn10_as_mAP_471.pt' \
    '0bd7dc2443af498c289a2e739f02ebb515d6aa3fd3ab9db539c86123ae368a4e' ||
    echo 'The sound model was not installed: sounds will not be named. Run this again to retry.' >&2
