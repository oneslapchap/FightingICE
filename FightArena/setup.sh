#!/bin/bash
# Works with the bash that ships with macOS. Run this from Terminal.
set -euo pipefail
cd "$(dirname "$0")"
if [[ "$(uname -s)" == Darwin ]]; then
    if [[ "$(uname -m)" != arm64 ]]; then
        echo "Use a native Apple Silicon terminal (uname -m should print arm64)." >&2
        exit 1
    fi
    if ! command -v brew >/dev/null; then
        echo "Install Homebrew from https://brew.sh and follow its Next steps first." >&2
        exit 1
    fi
    brew install openjdk@21 python@3.12
    export PATH="$(brew --prefix openjdk@21)/bin:$(brew --prefix python@3.12)/bin:$PATH"
fi
java -version
python3.12 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
.venv/bin/python -c 'from pyftg.socket.aio.gateway import Gateway'
mkdir -p downloads
fetch_zip() {
    local name="$1" sha="$2" dest="downloads/$1"
    local previous
    if [[ ! -f "$dest" ]]; then
        for previous in FightArena-Live-v2 FightArena-Realtime-v1.1 FightArena-Realtime-v1 FightArena-Tournament FightArena-Tournament-Old FightArena-Budget FightArena-Live FightArena-Cup FightArena-Google FightArena; do
            local cached="../$previous/downloads/$name"
            if [[ -f "$cached" ]] && printf '%s  %s\n' "$sha" "$cached" | shasum -a 256 -c - >/dev/null 2>&1; then
                echo "Reusing verified $name from $previous"
                cp "$cached" "$dest"
                break
            fi
        done
    fi
    if [[ ! -f "$dest" ]]; then
        echo "Downloading $name from the official v7.1 release ..."
        curl --fail --location --retry 2 --output "$dest.part" \
          "https://github.com/TeamFightingICE/FightingICE/releases/download/v7.1/$name"
        mv "$dest.part" "$dest"
    fi
    if ! printf '%s  %s\n' "$sha" "$dest" | shasum -a 256 -c -; then
        echo "Checksum failed. Move $dest aside, then run setup again." >&2
        exit 1
    fi
}
fetch_zip DareFightingICE-7.1.zip 510752a69a097b767677d3911b1407d6a08a721dad4faf2cb5b7a19b988f1c62
fetch_zip resource-7.1.zip 386fd713f901db00583054528ccfbce315953c157dc16231c4367416d86dce53
# Never overwrite the user's existing game files or logs.
unzip -nq downloads/DareFightingICE-7.1.zip
unzip -nq downloads/resource-7.1.zip -d FightingICE7.1
test -s FightingICE7.1/FightingICE.jar
test -s FightingICE7.1/data/characters/ZEN/Motion.csv
mkdir -p .build
java -m jdk.compiler/com.sun.tools.javac.Main -cp FightingICE7.1/FightingICE.jar -d .build Broadcast.java
.venv/bin/python -m unittest -q test_arena test_cup test_resume
bash cup.sh --version
echo 'Ready. Run   bash cup.sh demo --one-round   for a free rehearsal.'
