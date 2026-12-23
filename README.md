```
 █████╗ ██╗  ██╗████████╗
██╔══██╗██║ ██╔╝╚══██╔══╝
███████║█████╔╝    ██║
██╔══██║██╔═██╗    ██║
██║  ██║██║  ██╗   ██║
╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝
```

# Agent Knowledge Toolkit

A personal, git-backed knowledge base for coding agents. AKT captures the _why_
behind your work — decisions, rationale, and per-session handoffs — and surfaces
the relevant pieces back to a future agent when it starts a related task, across
all your repos.

![AKT demo — capture a decision, then recall it across repos](demo/akt-demo.gif)

The premise: a coding agent's biggest gap isn't the code, it's the **context** —
why something was built the way it was, what was tried and rejected, what to watch
out for. AKT makes capturing that nearly free, and — more importantly — makes it
**discoverable** at the moment a new task begins.

> **Status: pre-1.0, in daily use.** Capture, recall, continuity and the learning
> protocol are built. Commands and file formats can still change between minor
> versions. Plugin distribution is designed but not built (see
> [Status & roadmap](#status--roadmap)).

## How it works

- **Markdown is the source of truth.** Every unit of work is a `story.md` with a
  little frontmatter, plus lightweight `sessions/NN.md` handoffs. Plain files in a
  git repo — portable, diffable, tool-agnostic.
- **`INDEX.md` is a derived cache.** One line per story (decision + keywords + path),
  regenerated from the stories — never hand-edited. It's what makes recall fast and
  is safe to delete and rebuild.
- **Recall is a seam.** Given a task description, recall returns the most relevant
  story paths. Today that's keyword scoring over `INDEX.md` (a shared word counts for
  more the fewer stories hold it, and a long summary is marked down); it can be swapped for
  embeddings later **without changing any stored artifact**.
- **Capture is a byproduct.** You don't hand-write knowledge. The lifecycle commands
  prompt the agent to record the handoff/decision at the moment it already has the
  context in head.

Three tiers: `sessions/` (transient) → `story.md` (durable, per-task) → rules (durable,
global), with `INDEX.md` as the lens over the middle tier. A rule that applies in every
repo lives in `AGENTS.md` and loads in every session. A rule about one tool or platform
stays in `LEARNINGS.md`, and `akt recall` prints it when a task matches.

## Requirements

- Python 3.9+ (standard library only — no third-party dependencies)
- git

## Install

Zero-install — clone and run as a module from the repo:

```bash
git clone https://github.com/charlesxmorrissey/agent-knowledge-toolkit.git
cd agent-knowledge-toolkit
python3 -m akt --help
```

### Use it from any repo (recommended)

One command symlinks everything into place — the `akt` launcher onto your `PATH`
(`~/.local/bin/akt`), the slash commands into `~/.claude/commands/`, and the
auto-recall rule as `~/.claude/AKT.md` (imported from `~/.claude/CLAUDE.md`):

```bash
python3 -m akt install
```

Because they're symlinks, `git pull` in this repo updates the global install —
no re-copy step, ever. The installer is idempotent and never clobbers a real
file (it warns and leaves it; remove the file and re-run to link). After this,
`akt …` and the `/resume`, `/recall`, `/start-story`, `/update-story`,
`/finish-story`, `/wrap` slash commands work in every repo, and the auto-recall rule
tells the agent to recall relevant past stories before a non-trivial task and
capture the story when meaningful work wraps up — a no-op when AKT isn't
configured. (It's agent-instructed, not a hard hook, so it's smart and
low-noise but not 100% deterministic.)

To uninstall, remove the symlinks and the import line:
`rm ~/.local/bin/akt ~/.claude/AKT.md ~/.claude/commands/{resume,recall,start-story,update-story,finish-story,wrap,mine-learnings}.md`
and delete the `@AKT.md` line from `~/.claude/CLAUDE.md`.

Finally, initialize a knowledge base (a standalone git repo you keep wherever
you like — git-backing it gives you history and cross-machine sync):

```bash
akt init ~/knowledge
```

This scaffolds the knowledge base and records its path in `~/.claude/akt-config.md`
(override the config location with the `AKT_CONFIG` environment variable).

## Quick start

### If you use Claude Code — you're already done

With `akt install` and `akt init` run (above), the agent drives the whole
lifecycle itself:

1. **You start a task** → the agent recalls relevant past stories and reads
   them before writing code.
2. **You ship a feature/PR** → the agent distills what was decided (and why)
   into a story and commits it to the knowledge base.

Just work normally; the knowledge base accrues as a byproduct. You can also
invoke any step by hand with the slash commands (`/recall`, `/start-story`,
`/finish-story`, …) — see [Slash commands](#slash-commands-claude-code).

### The CLI underneath

The slash commands wrap a plain CLI — use it directly with other agents,
scripts, or by hand. A story's life, start to payoff:

```bash
# 1. Start a story (one per feature/PR). Prints the story directory,
#    relative to the knowledge base (the form every other command accepts).
STORY=$(akt start-story webapp "Auth token refresh" --date 2026-06-05)

# 2. Stopping mid-story? Leave a handoff for the next session:
akt end-session "$STORY" <<'EOF'
Done: moved refresh to lazy-on-401
Next: add tests
Watch out: token clock skew
EOF

# 3. Work done — write the distilled record, index it, and commit (+ push)
#    the knowledge base, all in one call:
#    (repo/slug/date fill in from the start-story skeleton; the summary and
#    keys can ride on the flags — or in a frontmatter block atop the body):
akt finish-story "$STORY" --stdin \
  --summary "Moved refresh from cron to lazy-on-401 to stop thundering-herd reauth" \
  --keys auth,token,rate-limit,webapp <<'EOF'
## Problem
Cron-based refresh caused thundering-herd reauth.
## Decisions
- Lazy refresh on 401 — because cron drift synchronized clients — rejected fixed-interval cron
## Outcome
Reauth storms gone; watch clock skew.
EOF

# 4. Weeks later, on a related task — the payoff:
akt recall "how do I refresh an auth token"
# -> stories/webapp/2026-06-05-auth-token-refresh/story.md
#        Moved refresh from cron to lazy-on-401 to stop thundering-herd reauth
```

Two more you'll want eventually: `akt update-story "$STORY" --stdin` appends a
dated update when the same thread continues, and `akt latest webapp` resumes
the most recent story for a repo without inventing a query. (`--date` defaults
to today; it's pinned above only so the paths in the example line up. A value
that is not `YYYY-MM-DD` exits 2 before anything is written, on every command
that takes it.)

When one story carries work that lands in several repos, `akt drift <story> --repos
components,assets` says which sibling moved past the story's last change.
At resume, a `newer` sibling means read its story or git log before building on the
main one. At wrap, `--pointer` appends a short templated update to each `stale`
sibling story linking the main story, so a session started in that repo finds the
record instead of a story that stopped a week earlier. A sibling whose newest update
already links the main story keeps its `stale` flag, and `--pointer` prints
`pointer skipped` for it and writes nothing.

## Commands

### CLI (`akt <command>` — or `python3 -m akt` from the repo without the launcher)

| Command                                                 | What it does                                                                                                                                                     |
| ------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `install`                                               | Symlink the launcher, slash commands, and auto-recall rule into `~/.local/bin` and `~/.claude` (idempotent; never clobbers real files)                           |
| `doctor [--quiet]`                                      | Make sure that the install and the knowledge base are healthy. It prints one line for each item, `ok` or `FAIL` with the command that fixes the problem. It changes nothing, and it exits 1 if an item fails. `--quiet` prints only the failed items. The items are: the configuration file, the install symlinks, the branch of the toolkit repo, the imports in the global `CLAUDE.md`, uncommitted and unpushed knowledge base changes, loose git objects above 50 MB, the index, the ledger, and the size of `AGENTS.md` |
| `init <path>`                                           | Create a knowledge base at `<path>`, add `.obsidian/` to its `.gitignore`, and record it in config                                                              |
| `start-story <repo> "<title>" [--date YYYY-MM-DD] [--keys a,b,c]` | Scaffold a story dir with `story.md` (keys seeded if given); prints the KB-relative path, and names on stderr the sections that the `finish-story` body must have. `sessions/` appears on the first `end-session`. A title with no ASCII letters or digits slugs to `title-<8-hex hash>` |
| `end-session <story_path>`                              | Write the next `sessions/NN.md` handoff (body from stdin; the first is `01.md`) and commit the knowledge base (pushing if a remote exists) — same atomic step as `finish-story` |
| `finish-story <story_path> [--stdin] [--summary "..."] [--keys a,b,c]` | Validate + write the distilled `story.md` (from stdin), append its `INDEX.md` line, and commit the knowledge base (pushing if a remote exists) — one atomic step; `--summary` / `--keys` set/override the frontmatter (so a stdin body needs none, and a written-but-unindexed story is repaired by re-running with `--summary` alone); a story with no keys is indexed with a warning |
| `update-story <story_path> --stdin [--date YYYY-MM-DD]` | Append a dated `## Update` section to an existing `story.md` (from stdin) and commit the knowledge base — for the next capture in an ongoing thread              |
| `recall "<query>" [--limit N]`                          | Print the most relevant story paths for a task (default 3), each with its summary indented beneath, then any graduated rule that matches the task and is not loaded in every session                                                               |
| `repo`                                                  | Print the current repo name: the `<repo>` that `latest` and `start-story` take. In a git worktree it is the name of the main checkout, not of the worktree directory |
| `latest <repo>`                                         | Print the most recently active story path (+ summary) for a repo — an `update-story` append counts as activity — resume without inventing a query. Ranked by the last knowledge base commit for each story, so a fresh clone gives the same answer; a story with uncommitted changes ranks by its file time                |
| `drift <story_path> --repos a,b [--pointer] [--date YYYY-MM-DD]` | Per sibling repo (resolved beside the main checkout of the current repo): its latest story with last-update line, its git head, and a flag against the main story's last KB commit — `newer` (read it at resume) and/or `stale` (its story predates the main one). `--pointer` appends a templated pointer update to each stale sibling story and commits the KB. It prints one line per stale sibling: `pointer appended: <path>`, or `pointer skipped: <path> (newest update already points here)` when the sibling already links the main story |
| `digest [--since YYYY-MM-DD]`                            | Print every story (all repos) created or updated since a date (default: today), newest first, with the first line of each qualifying update — a daily status from the KB |
| `reindex`                                               | Rebuild `INDEX.md` from all `story.md` files, and repair each story's frontmatter for YAML readers: the `tags` line from its `keys`, and quotes around a `summary` that needs them (a story that is already right is not touched). It also sets each rule comment to the hit count in the ledger: the core rules in the knowledge base `AGENTS.md`, and the rule files of the repo that you run it in (that edit is not committed) |

#### `akt learn` — evidence ledger

| Subcommand                                       | What it does                                     |
| ------------------------------------------------ | ------------------------------------------------ |
| `add <id> "<rule>" --story <repo>/<date>-<slug> [--lesson "<lesson>"]` | New candidate at hits 1. `--lesson` is the text that you gave to `match`, so `scores` knows which lesson had no match |
| `reinforce <id> --story <repo>/<date>-<slug> [--lesson "<lesson>"]` | Bump hits; prints `PROPOSE:` at threshold. `--lesson` is the text that you gave to `match`. Use it when `match` did not list the entry under that lesson. It also updates the hit count in the rule's comment: in the knowledge base `AGENTS.md` for a core rule, and in the current repo's `AGENTS.md` or `CLAUDE.md` for a repo-local rule |
| `graduate <id> [--core]`                         | Promote. A global rule stays in the ledger and `akt recall` prints it when a task matches; `--core` writes it to KB `AGENTS.md` so it loads in every session |
| `load <id> core\|recall`                          | Move a graduated global rule between KB `AGENTS.md` (every session) and the ledger (printed by recall on a match) |
| `merge <keep-id> <drop-id> [--rule "<text>"]`    | Fold one entry into another when the two are the same lesson. The kept entry gets the stories of the two entries, and the dropped entry leaves the ledger. A story that the two entries share counts as one hit. Prints `PROPOSE:` at threshold. A graduated rule cannot be the dropped entry. If the kept entry is a core rule, the hit count in KB `AGENTS.md` changes too |
| `wont <id>`                                      | Mark wont-graduate; stops proposals              |
| `list [--status STATUS] [--repo REPO] [--compact]` | Print the ledger; `--compact` = id + truncated rule (the scan-pass view) |
| `match "<lesson>"... [--limit N] [--status STATUS]` | Rank the ledger against each lesson and print the best few (default 5) with the full rule and a score (1.0 is one shared word that only one entry holds); the learnings pass uses this, so its cost does not grow with the ledger |
| `show <id>`                                      | Print one entry's full ledger line               |
| `prune`                                          | Print-only staleness report                      |
| `scores`                                         | Print the match scores from past runs: the score of each true match, and the top score of each lesson that had none |
| `pending`                                        | Print each lesson from the last `match` run that has no `reinforce`, no `add` and no `skip`, with its top three results. It prints nothing and exits 0 when each lesson has an action. If a lesson is left, it exits 1 |
| `skip "<lesson>"... [--why "<reason>"]`          | Record a lesson that you drop on purpose, so `pending` does not print it and `scores` counts it as skipped |

`match`, `reinforce`, `add` and `skip` each append one line to `akt-match-log.jsonl`. The file
is in the same directory as the configuration file, outside the knowledge base, so
`match` does not change the knowledge base. A match with `--status` is not recorded.
`scores` reads the log. If you reinforce an id after a match printed it, that match is a
true match. If two lessons in one run list the same id, the match belongs to the lesson
with the higher score for that id. If you add a new entry with `--lesson`, the lesson
that you name had no match, and its top score is a loose result. An add without
`--lesson` counts only if each lesson that is left has such an add. A reinforce with
`--lesson` gives the match to the lesson that you name. If `match` did not list that
entry, `scores` counts the lesson as matched outside the results. A lesson with no
action is unresolved, and `pending` prints the unresolved lessons of the last run. You
can delete the log at any time.

`--story` accepts the bare `<repo>/<date>-<slug>`, the `stories/`-prefixed form that
`recall` prints, and the `<kb-dirname>/stories/` form session notes carry. It must
resolve to an existing story directory; a malformed or missing path exits 2 before the
ledger is touched.

### Slash commands (Claude Code)

`.claude/commands/` provides thin wrappers that add the model judgment around the CLI:

- `/resume` — start of session: repo state, open GitHub issues, `akt latest`, read the story, pick up where you left off
- `/start-story` — begin a story for the current repo
- `/update-story` — append a dated update to an open story and commit it
- `/finish-story` — distill the story, index it, and commit + push the knowledge base
- `/recall` — surface and judge relevant past stories, and any graduated rule that matches the task, before starting work
- `/wrap` — end of session: capture the story (update vs. new), run the learnings pass, report what's open

`/resume` and `/wrap` each include a **repo extras** step: put a `## Resume extras`
or `## Wrap extras` section in the repo's CLAUDE.md/AGENTS.md and its steps run
at that point (trackers, timesheets, push policy). A repo can also ship its own
`.claude/commands/resume.md`/`wrap.md` to replace the shipped command entirely.

With the optional auto-recall rule installed (above), the agent runs `/recall` and
`/finish-story` on its own — you don't have to invoke them.

## Knowledge base layout

```
knowledge/
  stories/
    <repo>/<date>-<slug>/
      story.md          # source of truth: problem, decisions + why, outcome
      sessions/        # handoffs, created by `akt end-session` on first use (absent for single-session stories)
        01.md          #   01.md, 02.md, … appear when you end a session mid-story
  AGENTS.md             # core global rules: loaded in every session (`akt learn graduate --core`)
  LEARNINGS.md          # the ledger: candidates, and graduated rules that recall prints on a match
  INDEX.md              # derived search cache (regenerable; do not hand-edit)
```

`story.md` is intentionally tight; the high-value payload is the
**decision → because → rejected-alternative** line, the thing an agent can't
recover by reading code.

### Opening the knowledge base in Obsidian

The knowledge base works as an Obsidian vault with no extra setup. Three
details make it a good one, and none of them ties AKT to Obsidian:

- Every `story.md` carries a `tags` line next to `keys`, written as a YAML
  list (`tags: [auth, google-docs]`). Obsidian reads tags from `tags` and
  ignores `keys`. AKT writes `tags` from `keys` on every
  command that writes frontmatter, and `akt reindex` repairs any story where
  the two differ. A key is shaped into a tag by joining its words with a
  hyphen and dropping characters Obsidian does not allow (so `google docs`
  becomes `google-docs` and `form.js` becomes `formjs`); a purely numeric key
  gets no tag. `keys` stays the source of truth, and nothing in AKT reads
  `tags`. The first `akt reindex` after upgrading writes the line into every
  existing story without changing any story's modification time.
- Links between stories are relative markdown links, for example
  `[webapp/2026-06-05-auth](../../webapp/2026-06-05-auth/story.md)`. They
  resolve in Obsidian, on GitHub, and in any editor, so the graph view and
  backlinks fill in. `akt drift --pointer` writes its pointer that way; use
  the same form under `## Links`.
- `akt init` adds `.obsidian/` to the knowledge base `.gitignore`, so a
  vault's workspace file never rides along on a story commit. Re-run
  `akt init <path>` on an existing knowledge base to add the line.
- The `summary` line is valid YAML. AKT reads frontmatter with its own
  line parser, so a bare `: ` or ` #` inside a summary never bothered it.
  Obsidian and GitHub run a YAML parser. A `: ` makes the whole block fail
  and show as raw text, and a ` #` silently cuts the summary at that point.
  AKT wraps a summary in double quotes only when YAML needs it: a `: `, a
  ` #`, a trailing colon, or a leading quote, bracket, or dash. Quotes and
  backslashes inside are escaped. Recall, `latest`, and `INDEX.md` show the
  summary without the quotes. The first `akt reindex` after upgrading quotes
  every existing summary that needs it, without changing any story's
  modification time.

## Testing

```bash
python3 -m unittest discover -s tests
```

## Status & roadmap

**Shipped:**

- Kernel — `recall`, capture lifecycle (`start-story` / `end-session` / `finish-story`),
  `INDEX.md`, `reindex`, config, `init`.
- `akt` launcher + global slash commands — use it from any repo.
- `finish-story` commits **and pushes** the knowledge base in the same call — capture is
  atomic, with no separate commit step to forget. `recall` / `start-story` / `learn` warn (on
  stderr) when the KB has uncommitted changes, so a half-saved story never rots silently. A
  story that is merely open (started, not yet finished) is the expected mid-story state and
  does not trigger the warning.
- Optional auto-recall/capture rule (`claude/akt-rule.md`) — the agent runs recall before
  a task and captures a story when work wraps, without you invoking anything.
- Lessons from first heavy real-world use: `update-story` (mid-engagement appends, atomic
  commit), `latest <repo>` (resume without inventing a query), recall output with summaries,
  and a documented continue-vs-new-story convention.
- `akt install` — one-command, symlink-based setup: launcher, slash commands, rule file,
  and the `@AKT.md` import, idempotently. `git pull` updates the global install; no sync step.
- Learning protocol — recurring lessons accrue evidence in LEARNINGS.md via a capture-time
  pass, and graduate (through a y/n gate, with provenance) into repo-local rules, core
  global rules in AGENTS.md that load in every session, or global rules that `akt recall`
  prints when a task matches, so the always-loaded file stays small; /mine-learnings bootstraps the ledger
  from existing stories.
- Session-lifecycle commands — `/resume` and `/wrap` compose the per-verb commands into
  start/end-of-session routines, with a repo-extras hook (`## Resume extras` / `## Wrap extras`
  in the repo's CLAUDE.md) for project-specific steps; `/wrap` supersedes `/end-session`,
  and `akt install` prunes symlinks to retired commands.
- `digest [--since]` — cross-repo activity since a date (new stories + `## Update` appends),
  the knowledge-base half of a daily status; pipe it wherever your standup lives.
- `drift` — for a story whose work lands in several repos: which sibling repo moved past
  the story's last change, with `--pointer` to link stale sibling stories back to it.
- Ranking that holds up as the knowledge base grows: `recall` and `learn match` weight a
  shared word by how rare it is and mark a long text down, and `learn match` gives the
  learnings pass the few closest ledger entries, each with a score, so the pass does not
  read the whole ledger.
- `akt repo` — the repo name for `latest` and `start-story`, correct inside a git
  worktree. `latest` ranks by knowledge base commit time, so a second machine with a
  fresh clone resumes from the same story.
- `akt doctor` — one read-only command that makes sure that the install and the knowledge
  base are healthy, with the fix command for each problem. `/resume` runs it at the start
  of a session.
- Each command that commits the knowledge base also packs its git objects when about 500
  of them are loose. Each commit stores a new copy of the ledger, and git's own limit of
  6,700 objects let a knowledge base reach 87 MB of objects for 2.6 MB of stories.
- The hit count in a graduated rule's comment follows the ledger. `learn reinforce` updates
  it, `akt doctor` reports a comment that is behind, and `akt reindex` repairs it.
- Ledger upkeep: `learn merge` folds two entries that are the same lesson into one, and
  `learn scores` keeps the `learn match` scores from real runs. The first 17 paired lessons
  showed that no score cutoff separates a true match from a loose result, so `learn match`
  prints five results for each lesson (#75).
- `learn pending` prints the lessons that the learnings pass matched and then left with
  no action, and `/wrap` runs it after the pass. `learn skip` records a lesson that is
  dropped on purpose, and `learn reinforce --lesson` names the lesson for an entry that
  `match` did not list. In 11 days, 7 lessons went to `match` and got no action (#103).

**Works with your existing workflow.** AKT deliberately ships no planner, PR tool,
or review flow. Anything you already use — Superpowers, a Workflow script, your own
slash commands — plugs in at two touchpoints: `recall` before the work and
`finish-story` (or `update-story`) after it. The original design reserved a "planning /
workflow toolkit" layer for this; the ecosystem filled it, so that layer is retired.

**Next:**

1. **Distribution** (deferred) — a Claude Code plugin for public distribution (`akt install`
   covers single-user setup; the plugin is the answer for versioned, multi-user installs).

Design specs and implementation plans live in [`docs/superpowers/`](docs/superpowers/).
