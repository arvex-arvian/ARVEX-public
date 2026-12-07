#!/usr/bin/env bash
# On Gitea Actions (#123): put the gh stand-in first on PATH and tell the workflows' jq filters which
# logins are the office (OFFICE_BOTS). Run it from a checkout of the default branch, never a pull
# request's, as the first steps of a job:
#
#   - if: github.server_url != 'https://github.com'
#     uses: actions/checkout@...
#     with: { ref: "${{ github.event.repository.default_branch }}", path: .office-gh, sparse-checkout: scripts, persist-credentials: false }
#   - if: github.server_url != 'https://github.com'
#     run: bash .office-gh/scripts/gitea/use-gh.sh && rm -rf .office-gh
#
# The stand-in is copied to $RUNNER_TEMP, so a later checkout can't remove or replace it, and the
# checkout is removed so nothing commits it. On GitHub nothing calls this.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
dest="${RUNNER_TEMP:?}/gitea-gh"
mkdir -p "$dest"
cp "$here/gh" "$dest/gh"
cp "$here/milestone_rules.py" "$dest/milestone_rules.py"  # gh reads it from its own folder (#1594)
rm -rf "$dest/ghlib" && cp -R "$here/ghlib" "$dest/ghlib"  # gh's code, which it loads from its own folder (#1714)
chmod +x "$dest/gh"
echo "$dest" >> "${GITHUB_PATH:?}"
bots=$(python3 -I "$here/../office_bots.py")
echo "OFFICE_BOTS=$bots" >> "${GITHUB_ENV:?}"
echo "gh is the Gitea stand-in from the default branch; the office's comments come from: $bots"
