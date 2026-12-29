#!/bin/bash
# Optional one-time setup for personal CLI sessions on Apple Silicon.
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
    echo "Run bash setup.sh first." >&2
    exit 1
fi
if [[ "$(uname -s)" != Darwin ]] || ! command -v brew >/dev/null; then
    echo "This installer expects macOS with Homebrew." >&2
    exit 1
fi
export PATH="$PATH:$HOME/.local/bin:$HOME/.grok/bin"
unset OPENAI_API_KEY CODEX_API_KEY GEMINI_API_KEY GOOGLE_API_KEY XAI_API_KEY GROK_API_KEY
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN PERPLEXITY_API_KEY PPLX_API_KEY CLAUDE_CODE_OAUTH_TOKEN
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_APPLICATION_CREDENTIALS AGY_ADC_AUTH
if ! command -v codex >/dev/null; then brew install --cask codex; fi
if ! command -v agy >/dev/null; then brew install --cask antigravity-cli; fi
if ! command -v claude >/dev/null; then brew install --cask claude-code; fi
work=$(mktemp -d)
trap 'rm -f "$work/grok.sh" "$work/perplexity.sh"; rmdir "$work" || true' EXIT
if ! command -v grok >/dev/null; then
    echo "Installing Grok Build with the official x.ai installer."
    curl -fsSL --proto '=https' --proto-redir '=https' https://x.ai/cli/unified/install.sh -o "$work/grok.sh"
    bash "$work/grok.sh"
fi
if ! command -v perplexity >/dev/null; then
    echo "Installing Perplexity with the official releases.perplexity.ai installer."
    curl -fsSL --proto '=https' --proto-redir '=https' https://releases.perplexity.ai/install.sh -o "$work/perplexity.sh"
    sh "$work/perplexity.sh"
fi
for program in codex agy claude grok perplexity; do
    if ! command -v "$program" >/dev/null; then
        echo "Open a new Terminal, return to this folder and rerun bash clients.sh. Missing command $program." >&2
        exit 1
    fi
done
echo "Use personal accounts. Finish each browser sign-in before proceeding."
echo "1/5 ChatGPT"
if ! codex login status >/dev/null 2>&1; then codex login; fi
echo "2/5 Google Antigravity"
if ! agy login --status >/dev/null 2>&1; then agy login; fi
echo "3/5 Claude subscription"
if ! claude auth status >/dev/null 2>&1; then claude auth login; fi
echo "4/5 Grok Build"
grok login
echo "5/5 Perplexity Computer"
if ! perplexity account status --json 2>/dev/null | .venv/bin/python -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("signed_in") else 1)' 2>/dev/null; then
    perplexity login --account-only
fi
echo "Ready for the lineup check. Run  bash cup.sh check  or  bash cup.sh check --max"
