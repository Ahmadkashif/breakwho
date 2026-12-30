#!/usr/bin/env bash
# Fetch both API descriptions and set up the TypeScript compiler as the answer key. Needs curl, Node and npm.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/oracle
base=https://raw.githubusercontent.com/github/rest-api-description/f6e4f83cce295bae027f1e53bb6d36c97c945f5e/descriptions/api.github.com
curl -fsS -o data/changelog.md "$base/CHANGELOG.md"
for v in 2022-11-28 2026-03-10; do curl -fsS -o "data/$v.json" "$base/api.github.com.$v.json"; done
uv run python bench/what_if.py
cd data/oracle
npm init -y >/dev/null
npm install --ignore-scripts --no-audit --no-fund typescript@5.9.3 openapi-typescript@7.13.0 @types/node@26.6.12 octokit@5.0.7 \
  @octokit/rest@22.0.1 @octokit/core@7.0.8 @octokit/types@19.0.0 @actions/github@9.1.1 @actions/core
for v in 2022-11-28 2026-03-10 what-if; do npx --no-install openapi-typescript "../$v.json" -o "types-$v.d.ts"; done
