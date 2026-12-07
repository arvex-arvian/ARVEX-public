#!/usr/bin/env bash
# Runs one office role with the Claude Code CLI, for hosts where anthropics/claude-code-action can't run
# because it talks to GitHub's own API (the self-hosted Gitea, #122). It gives the same step outputs as the
# action, so nothing after it changes:
#   execution_file     the run's messages as one JSON array (what the action writes)
#   structured_output  the result's structured_output as compact JSON (only with a schema)
# and fails the step in the same cases: no result, an error result, a success after more turns than
# MAX_TURNS, or a schema run that returned no structured output.
#
# Env: PROMPT, MODEL, EFFORT (may be empty), TOOLS (comma-separated), MAX_TURNS, SCHEMA (may be empty), BUDGET (USD, empty or 0
# for no cap), LOG_NAME (file name in RUNNER_TEMP), CLAUDE_BIN, and CLAUDE_CODE_OAUTH_TOKEN or
# ANTHROPIC_API_KEY. Secrets stay in the environment: nothing here prints them.
set -uo pipefail

log="$RUNNER_TEMP/$LOG_NAME"
raw="$RUNNER_TEMP/${LOG_NAME%.json}.jsonl"

# Same splitting as the action: commas, each tool trimmed, empty ones dropped.
tools=$(tr ',' '\n' <<<"$TOOLS" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | grep -v '^$' | paste -sd, -)
args=(-p --output-format stream-json --verbose
  --model "$MODEL" --max-turns "$MAX_TURNS"
  # The action's settings input (no co-author lines or attribution).
  --settings '{"includeCoAuthoredBy": false, "attribution": {"commit": "", "pr": ""}}'
  # The checkout may be a pull request's branch: its .claude/settings.json (hooks) and .mcp.json would run
  # with the token in reach, so only the user settings above and no project MCP servers are loaded. The
  # action gets the same safety by restoring those files from the base branch.
  --setting-sources user --strict-mcp-config)
if [ -n "${EFFORT:-}" ]; then args+=(--effort "$EFFORT"); fi
if [ -n "$tools" ]; then args+=(--allowedTools "$tools"); fi
if [ -n "$SCHEMA" ]; then args+=(--json-schema "$SCHEMA"); fi
if awk -v b="${BUDGET:-0}" 'BEGIN { exit !(b > 0) }'; then args+=(--max-budget-usd "$BUDGET"); fi

echo "Claude Code starts with model $MODEL, effort ${EFFORT:-default}."
# The raw stream goes to "$raw" byte for byte, and a copy to live_lines.py for one short line per step while it runs
# (#1367). The exit code is the CLI's own (PIPESTATUS[1], read on the very next line), so the formatter can't change it,
# and `cat` drains whatever the formatter leaves unread, so the CLI never stalls or gets SIGPIPE if it stops or dies.
printf '%s' "$PROMPT" | "$CLAUDE_BIN" "${args[@]}" \
  | tee --output-error=warn "$raw" \
  | { python3 -I -u "$(dirname "$0")/live_lines.py"; cat >/dev/null; }
codes=("${PIPESTATUS[@]}"); code=${codes[1]}

# One JSON message per line; anything else on stdout is skipped rather than losing the whole log.
if ! jq -nR '[inputs | fromjson? | select(type == "object")]' "$raw" >"$log"; then echo '[]' >"$log"; fi
echo "execution_file=$log" >>"$GITHUB_OUTPUT"

summary=$(jq -c '[.[] | select(.type == "result")] | last
  | if . == null then null else {subtype, is_error, num_turns, total_cost_usd} end' "$log")
echo "Claude Code exited with $code; result: $summary"
echo "Claude Code reported model: $(jq -r '[.[] | select(.type == "system" and .subtype == "init")] | first | .model // "none"' "$log")"
# The run's last message goes in the job log too, because the artifact upload can time out on Gitea and lose it
# (#1245). Each line gets a prefix so nothing in it can act as a workflow command.
jq -r '[.[] | select(.type == "result")] | last | .result // ""' "$log" | head -c 1500 | sed 's/^/> /'
echo
if [ "$summary" = null ]; then
  echo "::error::No result message received from Claude."
  exit 1
fi

ok=$(jq -r '[.[] | select(.type == "result")] | last | (.subtype == "success") and (.is_error | not)' "$log")
turns=$(jq -r '[.[] | select(.type == "result")] | last | .num_turns // 0' "$log")
if [ "$ok" = true ] && [ "$turns" -gt "$MAX_TURNS" ]; then
  echo "::error::Claude reported a successful result after $turns turns, exceeding the configured maximum of $MAX_TURNS."
  exit 1
fi

if [ -n "$SCHEMA" ]; then
  structured=$(jq -c '[.[] | select(.type == "result")] | last | .structured_output // empty' "$log")
  if [ "$ok" != true ] || [ -z "$structured" ]; then
    echo "::error::--json-schema was provided but Claude did not return structured_output. Result subtype: $(jq -r '[.[] | select(.type == "result")] | last | .subtype' "$log")"
    exit 1
  fi
  delim="OUT_$(openssl rand -hex 8)"
  { echo "structured_output<<$delim"; echo "$structured"; echo "$delim"; } >>"$GITHUB_OUTPUT"
fi

if [ "$ok" != true ]; then
  errors=$(jq -r '[.[] | select(.type == "result")] | last | (.errors // []) | join(", ")' "$log")
  echo "::error::Claude execution failed: ${errors:-the result is an error}"
  exit 1
fi
