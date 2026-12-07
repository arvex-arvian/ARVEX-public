# Office jobs on the local brain (#1100)

Dilshan, 30 Oct: simple office jobs run on the free local brain, and Claude does only the hard work. Off by default:
this week (26 Nov) he wants the plan's usage used, not saved, so nothing changes until `OFFICE_LOCAL_BRAIN=on`.

## What goes where

| Local (qwen2.5:3b on Ollama, #959/#960) | Claude |
|---|---|
| status checks and summaries (`status`, `summary`) | building and fixing code (`build`, `fix`) |
| small, docs-only reviews (`docs-review`) | code reviews that aren't trivial, security reviews, the approver |
| filing and tidying tickets (`ticket-tidy`) | any input over 24,000 characters |
| CI triage: which step failed and why (`ci-triage`) | anything the local model gets wrong (below) |

## Fallback

`ask_local` returns no answer, and Claude takes the job, when the local model is unreachable, takes over 90 s,
answers nothing, or fails the job's format check (each job kind brings its own check, for example "starts with
`SUMMARY:`" or "is JSON with these keys"). The reason goes in the log. A local answer is never half used.

## Privacy

The model address must be `127.0.0.1`, `localhost` or `[::1]`, or the job goes to Claude: nothing leaves the office PC
on this path, so private text (tickets, logs) is safe with it. The model runs with temperature 0.

## Usage saved

One JSON line per job (`record`): when, the kind, where it ran, why, and the Claude tokens saved, an estimate per kind
from `LOCAL_KINDS`. The dashboard and the usage report can add these up by kind; they must show them as estimates.

## Slices

1. This one: `scripts/office_local_brain.py` with route, local call, fallback and log, plus tests. No workflow uses it.
2. CI triage: the office runners run in Docker, so the job reaches the host's Ollama through the runner's
   `--add-host` (as Gitea's name is today), or the triage runs on the delivery lead on the host. Then it's wired into
   one workflow behind `OFFICE_LOCAL_BRAIN`, and its saved tokens are shown on the dashboard.
3. Summaries and ticket tidying, one kind at a time, each with its own format check and a week of logs before the
   next.

Never local: anything that writes code, approves, or judges security.

## First job: CI triage (`scripts/office_ci_triage.py`)

`python scripts/office_ci_triage.py failed-job.log` prints a `CI-TRIAGE:` block: the failing tests and their error
types, a ruff problem, or a job that ran out of time. It reads a log as Gitea's job log API returns it (a time stamp on
every line, colour codes) and ruff's default and concise output. Plain rules find these without any model, so most
triage costs nothing even with `OFFICE_LOCAL_BRAIN` off. Only a log the rules can't read goes to the local brain (with
the switch on), and only an answer of at most three lines that starts with `CI-TRIAGE:` is used; otherwise the line
says Claude should read the log. With `OFFICE_LOCAL_BRAIN_LOG` set to a path outside the checkout, each run is a line
there (`ran`: `rules`, `local` or `claude`); unset, nothing is written. `--usage <that file>` adds up the jobs and the
estimated tokens saved by kind, for the dashboard and the usage report.

Owner: devops-engineer. It needs no Gitea or network (it reads a log file; the local brain is on this PC), its cost
is one regex pass per failed job, and nothing schedules it yet: whoever runs it sees the output and exit code (2 for a
log it can't read). Row in `docs/office-runbook.d/070-office-processes.md`.

The revise round (`office-revise.yml`, #2133) runs the default branch's copy on each failing CI job's log and puts the
block above the log tail in `reviews.md`. The block comes partly from a log a PR author controls, so `reviews.md` quotes
it as data. The HQ dashboard counts these triages from the fix jobs' logs ("CI triages without Claude"). It shows only
the count: the fix round still reads the full tail, so no Claude tokens are saved yet.

- **Gitea down or a log that can't be read:** `reviews.md` says the log could not be read, and that job gets no
  triage and no tail. An empty log never turns into "no failure found".
- **10x load:** at most 3 failing jobs per round, each a few regex passes over one log; the local brain stays off in CI.
- **Who notices a broken triage:** each failure prints "the triage did not run" in `reviews.md`, which the developer
  reads, and the traceback goes to the fix job's log. The dashboard count also stops growing while CI keeps going red.

## Second job: area label suggestions (`scripts/office_label_suggest.py`, #2192)

`python scripts/office_label_suggest.py ticket.json` (`{"title", "body"}`) prints one `LABELS:` line with up to three
areas (`area: voice`, `area: face`, `area: lights`, `area: desk`, `area: youtube`, `area: phone`, `area: office`,
`area: security`, `area: windows`, `area: docs`). Plain rules come first: paths the ticket names count most, then
whole-word keywords in the title, then in the body; areas at half the best score or less are dropped. Only a ticket
the rules can't place goes to the local brain (switch on), and only an answer naming known areas is used; otherwise
the line says Claude should sort it. A path counts once, for its longest prefix (`web/phone/...` is phone, not face).
With `OFFICE_LOCAL_BRAIN_LOG` set, each run is a `label-suggest` line in that log (`ran`: `rules`, `local` or `claude`;
about 2,500 Claude tokens saved per job done without Claude, an estimate); unset, nothing is written. **Suggestions
only:** nothing labels a ticket, no workflow runs it, and the `area:` labels are proposed names that don't exist on the
tracker until Dilshan says yes.

Owner: devops-engineer. Row in `docs/office-runbook.d/070-office-processes.md`.

- **Gitea or network down:** needs neither; it reads a ticket file, and the local brain is on this PC.
- **10x load:** a few regex passes per ticket; the local model is asked only for a ticket the rules can't place.
- **Who notices a broken run:** nothing schedules it yet, so whoever runs it sees the `LABELS:` line, or one stderr
  line and exit 2 for a ticket file it can't read.
