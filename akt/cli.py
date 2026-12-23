"""Command-line dispatch for the AKT kernel."""
import argparse
import re
import sys
from datetime import date as _date
from pathlib import Path

from akt import config
from akt import doctor as doctor_mod
from akt import story as story_mod
from akt import recall as recall_mod
from akt import index as index_mod
from akt import init as init_mod
from akt import install as install_mod
from akt import gitkb
from akt import learn as learn_mod
from akt import matchlog
from akt import drift as drift_mod
from akt.paths import rel_to_kb


def _unsaved_paths(kb):
    """KB paths with uncommitted changes, minus files inside an open story.

    An untracked skeleton (and its session handoffs) is what start-story is
    supposed to leave behind until finish-story commits it (issue #45); only
    modified tracked files and untracked files outside an open story count.
    """
    return [path for code, path in gitkb.status_entries(kb)
            if not (code == "??" and story_mod.is_open_story(kb, path))]


def _warn_if_dirty(kb):
    if _unsaved_paths(kb):
        sys.stderr.write(
            "⚠ knowledge base has uncommitted changes — a prior story "
            "may not have been saved; run /finish-story or commit it\n"
        )


def _print_entry(entry):
    # Path first on its own line (consumers parse paths), summary indented under it.
    print(entry["path"])
    if entry.get("summary"):
        print("    " + entry["summary"])


def _print_drift_row(row, root):
    """repo: flags / story line / head line. Missing parts are said, not skipped."""
    from datetime import datetime as _dt
    story, head = row["story"], row["head"]
    missing = []
    if not story:
        missing.append("no story")
    if not head:
        missing.append("no repo at ../{}".format(row["repo"]))
    label = ", ".join(row["flags"]) if row["flags"] else ("current" if not missing else "")
    parts = [p for p in (label, ", ".join(missing)) if p]
    print("{}: {}".format(row["repo"], ", ".join(parts)))
    if story:
        upd = story["update"]
        if upd and len(upd[1]) > 140:
            upd = (upd[0], upd[1][:139] + "…")  # a paragraph-long first line swamps the report
        tail = "update {}: {}".format(*upd) if upd else "no updates"
        print("    {}  ({}, {})".format(story["path"],
              _dt.fromtimestamp(story["changed"]).strftime("%Y-%m-%d %H:%M"), tail))
    if head:
        print("    head {} {} {}".format(
            _dt.fromtimestamp(head["time"]).strftime("%Y-%m-%d %H:%M"), head["sha"], head["subject"]))


def _resolve_story_dir(kb, story_path):
    """Resolve a story-path argument to an existing story directory.

    Accepts the forms agents actually pass: absolute, KB-relative (as recall
    prints), or CWD-relative — with or without a trailing /story.md.
    Exits cleanly instead of letting a raw FileNotFoundError escape.
    """
    p = Path(story_path)
    if p.name == "story.md":
        p = p.parent
    if p.is_absolute() or not kb:
        candidates = [p]
    else:
        p = _strip_kb_dirname(kb, p)
        # Accept both <repo>/<date>-<slug> and the stories/-prefixed form
        # recall prints, so either can be copy-pasted (issue #21).
        candidates = [Path(kb) / p, p]
        if p.parts and p.parts[0] != "stories":
            candidates.insert(1, Path(kb) / "stories" / p)
    for c in candidates:
        if c.is_dir():
            return c
    sys.stderr.write(
        "story not found: {} (tried: {})\n".format(
            story_path, ", ".join(str(c) for c in candidates)
        )
    )
    sys.exit(2)


def _strip_kb_dirname(kb, p):
    """Drop a leading <basename(kb)>/stories/ pair, the form session notes carry
    when the KB checkout sits beside the repos (issue #53). Only the pair is
    stripped: a bare <repo>/<date>-<slug> whose repo shares the KB's name stays."""
    parts = Path(p).parts
    if kb and len(parts) > 2 and parts[0] == Path(kb).name and parts[1] == "stories":
        return Path(*parts[1:])
    return Path(p)


_LEARN_STORY_RE = re.compile(r"[^/\s]+/\d{4}-\d{2}-\d{2}-[^/\s]+")


def _normalize_learn_story(s, kb=None):
    """Ledger stories are <repo>/<date>-<slug>; also accept the
    stories/-prefixed (and /story.md-suffixed) form recall prints (issue #21)
    and the <kb-dirname>/stories/-prefixed form session notes carry (issue #53).

    The result must have that exact shape and name a directory under
    <kb>/stories/ — a failed shell glob once passed a bare "<repo>/" and
    reinforce wrote it into the ledger as a story (issue #57). Exits 2 before
    anything is written.
    """
    raw = s
    s = s.strip().strip("/")
    if s.endswith("/story.md"):
        s = s[: -len("/story.md")]
    s = _strip_kb_dirname(kb, s).as_posix()
    if s.startswith("stories/"):
        s = s[len("stories/"):]
    if not _LEARN_STORY_RE.fullmatch(s):
        sys.stderr.write(
            "invalid --story {!r}: expected <repo>/<date>-<slug> "
            "(e.g. webapp/2026-07-01-auth-refresh)\n".format(raw)
        )
        sys.exit(2)
    story_dir = Path(kb) / "stories" / s if kb else None
    if story_dir is not None and not story_dir.is_dir():
        sys.stderr.write("story not found: {} (no such directory: {})\n".format(s, story_dir))
        sys.exit(2)
    return s


def _require_kb():
    kb = config.get("knowledge_base_path")
    if not kb:
        sys.stderr.write("No knowledge_base_path configured. Run: python3 -m akt init <path>\n")
        sys.exit(2)
    return kb


def build_parser():
    p = argparse.ArgumentParser(prog="akt")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("init", help="create a knowledge base and record it in config")
    pi.add_argument("path")

    sub.add_parser("install", help="symlink launcher, slash commands, and rule into ~/.claude and ~/.local/bin")

    pdoc = sub.add_parser(
        "doctor", help="check the install and the knowledge base; changes nothing, exits 1 on a failed check")
    pdoc.add_argument("--quiet", action="store_true", help="print only the failed checks")

    ps = sub.add_parser("start-story", help="scaffold a new story")
    ps.add_argument("repo")
    ps.add_argument("title")
    ps.add_argument("--date", default=None)
    ps.add_argument("--keys", default=None, help="comma-separated keys to seed the skeleton's frontmatter")

    pe = sub.add_parser("end-session", help="write a session handoff from stdin and commit")
    pe.add_argument("story_path")

    pf = sub.add_parser("finish-story", help="distill story.md (from stdin) and index it")
    pf.add_argument("story_path")
    pf.add_argument("--stdin", action="store_true", help="read distilled story.md body from stdin")
    pf.add_argument("--summary", default=None,
                    help="one-line summary for the frontmatter (overrides the body's summary line) "
                         "— what recall matches on")
    pf.add_argument("--keys", default=None,
                    help="comma-separated keys for the frontmatter (overrides the body's keys line)")

    pu = sub.add_parser("update-story", help="append a dated update section (from stdin) and commit")
    pu.add_argument("story_path")
    pu.add_argument("--stdin", action="store_true", help="read the update body from stdin")
    pu.add_argument("--date", default=None)

    pr = sub.add_parser("recall", help="print ranked story paths (with summaries) for a query")
    pr.add_argument("query")
    pr.add_argument("--limit", type=int, default=3)

    pl = sub.add_parser("latest", help="print the most recent story path for a repo")
    pl.add_argument("repo")

    pd = sub.add_parser("digest", help="print stories (all repos) created or updated since a date")
    pd.add_argument("--since", default=None, help="YYYY-MM-DD, inclusive (default: today)")

    pdr = sub.add_parser("drift", help="which sibling repos moved past a story's last change (issue #61)")
    pdr.add_argument("story_path", help="the main story; siblings are compared against its last KB commit")
    pdr.add_argument("--repos", required=True, help="comma-separated sibling repo names, resolved as ../<repo>")
    pdr.add_argument("--pointer", action="store_true",
                     help="append a templated pointer update to each stale sibling story and commit the KB")
    pdr.add_argument("--date", default=None, help="YYYY-MM-DD for the pointer heading (default: today)")

    sub.add_parser("reindex", help="rebuild INDEX.md from all story.md files")

    sub.add_parser(
        "repo", help="print the current repo name: the <repo> that latest and start-story take")

    plearn = sub.add_parser("learn", help="evidence ledger: add/reinforce/match/pending/skip/merge/graduate/load/wont/list/show/prune/scores")
    lsub = plearn.add_subparsers(dest="learn_cmd", required=True)

    la = lsub.add_parser("add", help="new candidate at hits 1")
    # Positionals stay; --id/--rule are aliases agents guess from the sibling
    # verbs' flag style (issue #22).
    la.add_argument("id", nargs="?", default=None)
    la.add_argument("rule", nargs="?", default=None)
    la.add_argument("--id", dest="id_opt", help="alias for the positional id")
    la.add_argument("--rule", "--text", dest="rule_opt", help="alias for the positional rule")
    la.add_argument("--story", required=True, help="<repo>/<date>-<slug>")
    la.add_argument("--lesson", default=None,
                    help="the lesson text as it was passed to `learn match`, so `learn scores` "
                         "knows which lesson had no match")
    la.add_argument("--date", default=None)

    lr = lsub.add_parser("reinforce", help="bump hits; prints PROPOSE: at threshold")
    lr.add_argument("id")
    lr.add_argument("--story", required=True)
    lr.add_argument("--lesson", default=None,
                    help="the lesson text as it was passed to `learn match`, for an entry "
                         "that match did not list under that lesson")
    lr.add_argument("--date", default=None)

    lg = lsub.add_parser(
        "graduate", help="promote; a global rule is printed by recall on a match")
    lg.add_argument("id")
    lg.add_argument("--core", action="store_true",
                    help="global scope: write the rule to KB AGENTS.md so it loads in every session")

    lload = lsub.add_parser(
        "load", help="move a graduated global rule: core (every session) or recall (on a match)")
    lload.add_argument("id")
    lload.add_argument("where", choices=("core", "recall"))

    lmerge = lsub.add_parser(
        "merge", help="fold one entry into another when both are the same lesson")
    lmerge.add_argument("keep_id", metavar="keep-id")
    lmerge.add_argument("drop_id", metavar="drop-id")
    lmerge.add_argument("--rule", default=None,
                        help="replace the kept rule text, for when the dropped wording was better")

    lw = lsub.add_parser("wont", help="mark wont-graduate; stops proposals")
    lw.add_argument("id")

    ll = lsub.add_parser("list", help="print the ledger")
    ll.add_argument("--status", default=None, choices=learn_mod.STATUSES)
    ll.add_argument("--repo", default=None, help="only entries with a story in this repo")
    ll.add_argument("--compact", action="store_true",
                    help="id + truncated rule per line; full text via `akt learn show <id>`")

    lshow = lsub.add_parser("show", help="print one entry's full ledger line")
    lshow.add_argument("id")

    lm = lsub.add_parser(
        "match", help="rank ledger entries against a lesson; prints the best few")
    lm.add_argument("lesson", nargs="+",
                    help="one lesson per argument, each in quotes")
    lm.add_argument("--limit", type=int, default=5, help="entries per lesson (default 5)")
    lm.add_argument("--status", default=None, choices=learn_mod.STATUSES,
                    help="rank only this status (default: all)")

    lsub.add_parser("prune", help="print-only staleness report")

    lsub.add_parser(
        "scores", help="match scores from past runs: true matches against lessons with none")

    lsub.add_parser(
        "pending", help="lessons from the last `learn match` run with no reinforce, add or skip")

    lskip = lsub.add_parser("skip", help="record a matched lesson that is dropped on purpose")
    lskip.add_argument("lesson", nargs="+", help="one lesson per argument, as passed to `learn match`")
    lskip.add_argument("--why", default=None, help="the reason, kept in the log")

    return p


def _require_iso_date(value):
    """Exit 2 unless `value` is YYYY-MM-DD. Story dirs and `## Update` headings
    embed the date verbatim, so a slash date nests the story out of reach of
    reindex/latest/digest and an update heading the digest regex never matches
    (issue #60). Same guard `learn` and `digest` already apply."""
    try:
        _date.fromisoformat(value)
    except ValueError:
        sys.stderr.write("error: --date must be YYYY-MM-DD\n")
        sys.exit(2)
    return value


def _note_unmatched_lesson(lesson):
    if lesson and not matchlog.lesson_in_last_pass(lesson):
        sys.stderr.write(
            "note: --lesson is not a lesson from the last `akt learn match` run, so "
            "`akt learn scores` cannot pair it; pass the text as it was given to match\n")


def _current_repo(kb):
    """The repo the command runs in, or None outside one and in the knowledge base."""
    root = gitkb.repo_root(".")
    if root is None or Path(root).resolve() == Path(kb).resolve():
        return None
    return Path(root)


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    args = build_parser().parse_args(argv)

    if args.cmd == "init":
        print(init_mod.init_kb(args.path))
        return 0

    if args.cmd == "doctor":
        results = doctor_mod.run()
        for result in results:
            if not (args.quiet and result[0]):
                print(doctor_mod.format_line(result))
        return 0 if all(r[0] for r in results) else 1

    if args.cmd == "install":
        return install_mod.install()

    if args.cmd == "start-story":
        kb = _require_kb()
        _warn_if_dirty(kb)
        d = _require_iso_date(args.date or _date.today().isoformat())
        # KB-relative, matching what recall/latest print and what finish-story/
        # update-story resolve — an absolute path here got re-resolved against
        # knowledge_base_path and doubled (issue #39).
        print(rel_to_kb(kb, story_mod.start_story(kb, args.repo, args.title, d, keys=args.keys)))
        # On stderr so the path stays alone on stdout. A body with other
        # headings fails finish-story and costs a full rewrite (issue #96).
        print("note: finish-story needs these sections in the body: {}".format(
            ", ".join(story_mod.REQUIRED_SECTIONS)), file=sys.stderr)
        return 0

    if args.cmd == "end-session":
        kb = _require_kb()
        sp = _resolve_story_dir(kb, args.story_path)
        body = "" if sys.stdin.isatty() else sys.stdin.read()
        print(story_mod.end_session(sp, body))
        # Same atomic-capture rule as finish-story/update-story (issue #48): a
        # handoff exists to outlive the session, so it is committed and pushed
        # in the same invocation rather than left as a step the agent must
        # remember. On an open story this also commits the untracked skeleton.
        sys.stderr.write(gitkb.commit_kb(kb, "session: {}/{}".format(sp.parent.name, sp.name)) + "\n")
        return 0

    if args.cmd == "finish-story":
        kb = _require_kb()
        sp = _resolve_story_dir(kb, args.story_path)
        body = sys.stdin.read() if args.stdin else None
        try:
            line = story_mod.finish_story(kb, sp, body, keys=args.keys, summary=args.summary)
        except ValueError as err:
            # The repair hint names the real path so it can be pasted as-is.
            sys.stderr.write(str(err).replace("<story_path>", args.story_path) + "\n")
            sys.exit(2)
        print(line)
        if not index_mod.parse_index_line(line)["keys"]:
            # Indexed anyway (issue #43) — keys only widen recall's match set.
            sys.stderr.write(
                "warning: no keys — recall will match this story on its summary and "
                "slug only; add some with: akt finish-story {} --keys a,b,c\n".format(args.story_path)
            )
        # Atomic capture: index + commit happen in one CLI invocation so the
        # commit can't be left as a separate step the agent forgets to run.
        sys.stderr.write(gitkb.commit_kb(kb, "story: {}/{}".format(sp.parent.name, sp.name)) + "\n")
        return 0

    if args.cmd == "update-story":
        kb = _require_kb()
        sp = _resolve_story_dir(kb, args.story_path)
        body = sys.stdin.read() if args.stdin else ""
        d = _require_iso_date(args.date or _date.today().isoformat())
        try:
            print(story_mod.update_story(sp, body, d))
        except ValueError as err:
            sys.stderr.write(str(err) + "\n")
            sys.exit(2)
        # Same atomic-capture rule as finish-story: append + commit in one invocation.
        sys.stderr.write(gitkb.commit_kb(kb, "story update: {}/{}".format(sp.parent.name, sp.name)) + "\n")
        return 0

    if args.cmd == "repo":
        # Outside a git repo the directory name is the only name there is.
        print((gitkb.repo_root() or Path.cwd()).name)
        return 0

    if args.cmd == "recall":
        kb = _require_kb()
        _warn_if_dirty(kb)
        for entry in recall_mod.recall(kb, args.query, args.limit):
            _print_entry(entry)
        # Graduated rules that are not loaded in every session (issue #77).
        # Printed after the stories so the story lines keep their shape.
        rules = learn_mod.rules_for(kb, args.query)
        if rules:
            print("rules that match this task (follow them):")
            for entry in rules:
                print("  - [{}] {}".format(entry["id"], entry["rule"]))
        return 0

    if args.cmd == "latest":
        kb = _require_kb()
        _warn_if_dirty(kb)
        entry = recall_mod.latest(kb, args.repo)
        if entry:
            _print_entry(entry)
        return 0

    if args.cmd == "digest":
        kb = _require_kb()
        since = args.since or _date.today().isoformat()
        try:
            _date.fromisoformat(since)
        except ValueError:
            print("error: --since must be YYYY-MM-DD", file=sys.stderr)
            return 2
        for entry in recall_mod.digest(kb, since):
            _print_entry(entry)
            for d, first in entry["updates"]:
                print("    update {}: {}".format(d, first))
        return 0

    if args.cmd == "drift":
        kb = _require_kb()
        sp = _resolve_story_dir(kb, args.story_path)
        main_rel = rel_to_kb(kb, sp)
        d = _require_iso_date(args.date or _date.today().isoformat())
        repos = [r.strip() for r in args.repos.split(",") if r.strip()]
        # Siblings sit beside the current repo. From the main checkout, not
        # from cwd: in a worktree or a subdirectory cwd's parent is not where
        # the sibling repos are (issue #73).
        root = (gitkb.repo_root() or Path.cwd()).parent
        rows = drift_mod.drift(kb, main_rel, repos, root)
        for row in rows:
            _print_drift_row(row, root)
        if args.pointer:
            # One line per stale sibling, so a run that writes nothing does
            # not read as a failed pointer step (issue #71).
            outcomes = drift_mod.pointer(kb, main_rel, rows, d)
            for rel, outcome in outcomes:
                if outcome == "appended":
                    print("pointer appended: {}".format(rel))
                else:
                    print("pointer skipped: {} (newest update already points here)".format(rel))
            if not outcomes:
                print("pointer: no stale sibling story")
            if any(o == "appended" for _, o in outcomes):
                sys.stderr.write(gitkb.commit_kb(kb, "drift pointers: {}".format(sp.name)) + "\n")
        return 0

    if args.cmd == "reindex":
        kb = _require_kb()
        lines, written = index_mod.reindex(kb, with_written=True)
        report = "{} stories indexed, {} frontmatter repaired".format(len(lines), len(written))
        root = _current_repo(kb)
        try:
            synced = learn_mod.sync_rule_hits(kb)
            local = learn_mod.sync_repo_rule_hits(kb, root) if root else []
        except ValueError:  # the ledger does not parse
            synced, local = [], []
        if synced:
            report += ", {} rule hit count(s) updated".format(len(synced))
        if local:
            report += ", {} rule hit count(s) updated in {} (not committed)".format(
                len(local), root.name)
        print(report)
        return 0

    if args.cmd == "learn":
        kb = _require_kb()
        _warn_if_dirty(kb)
        today = getattr(args, "date", None) or _date.today().isoformat()
        try:
            _date.fromisoformat(today)  # reject e.g. --date 07/30/2026 before it ever hits the ledger
            if args.learn_cmd == "add":
                learn_id = args.id_opt or args.id
                rule = args.rule_opt or args.rule
                if not (learn_id and rule):
                    sys.stderr.write(
                        'usage: akt learn add <id> "<rule>" --story <repo>/<date>-<slug>\n'
                    )
                    sys.exit(2)
                entry = learn_mod.add(kb, learn_id, rule,
                                      _normalize_learn_story(args.story, kb), today)
                print(learn_mod.build_learning_line(entry))
                _note_unmatched_lesson(args.lesson)
                matchlog.log_action("add", learn_id, args.lesson)
                sys.stderr.write(gitkb.commit_kb(kb, "learn: add {}".format(learn_id)) + "\n")
            elif args.learn_cmd == "reinforce":
                threshold = int(config.get("learn_threshold") or 3)
                entry, proposal = learn_mod.reinforce(
                    kb, args.id, _normalize_learn_story(args.story, kb), today, threshold)
                print(learn_mod.build_learning_line(entry))
                if entry["status"] == "graduated-repo":
                    root = _current_repo(kb)
                    done = learn_mod.sync_repo_rule_hits(kb, root, only=args.id) if root else []
                    if done:
                        print("(repo-local: the hit count in {} is now {}, not committed)".format(
                            done[0][0], entry["hits"]))
                    else:
                        print("(repo-local: the hit count is now {}, and the comment in that "
                              "repo's AGENTS.md/CLAUDE.md still shows the old one)".format(entry["hits"]))
                if proposal:
                    print(proposal)
                _note_unmatched_lesson(args.lesson)
                matchlog.log_action("reinforce", args.id, args.lesson)
                sys.stderr.write(gitkb.commit_kb(kb, "learn: reinforce {}".format(args.id)) + "\n")
            elif args.learn_cmd == "graduate":
                entry, block = learn_mod.graduate(kb, args.id, core=args.core)
                print(block)
                if entry["status"] == "graduated-repo":
                    print("(repo-local: append the block above to that repo's AGENTS.md/CLAUDE.md and commit it with the work)")
                elif entry["status"] == "graduated-recall":
                    print("(on recall: `akt recall` prints this rule when a task matches; "
                          "`akt learn load {} core` loads it in every session)".format(args.id))
                else:
                    print("(core: written to the knowledge base AGENTS.md, loads in every session)")
                sys.stderr.write(gitkb.commit_kb(kb, "learn: graduate {}".format(args.id)) + "\n")
            elif args.learn_cmd == "load":
                entry, found = learn_mod.set_load(kb, args.id, args.where)
                print(learn_mod.build_learning_line(entry))
                if args.where == "core":
                    print("(core: written to the knowledge base AGENTS.md, loads in every session)")
                elif found:
                    print("(on recall: removed from the knowledge base AGENTS.md; "
                          "`akt recall` prints it when a task matches)")
                else:
                    print("(on recall: no block for this id was in the knowledge base AGENTS.md, "
                          "so only the status changed)")
                sys.stderr.write(gitkb.commit_kb(kb, "learn: load {} {}".format(args.id, args.where)) + "\n")
            elif args.learn_cmd == "merge":
                threshold = int(config.get("learn_threshold") or 3)
                entry, proposal, note = learn_mod.merge(
                    kb, args.keep_id, args.drop_id, threshold, args.rule)
                print(learn_mod.build_learning_line(entry))
                if note:
                    print(note)
                if proposal:
                    print(proposal)
                sys.stderr.write(gitkb.commit_kb(
                    kb, "learn: merge {} into {}".format(args.drop_id, args.keep_id)) + "\n")
            elif args.learn_cmd == "wont":
                entry = learn_mod.wont(kb, args.id)
                print(learn_mod.build_learning_line(entry))
                sys.stderr.write(gitkb.commit_kb(kb, "learn: wont-graduate {}".format(args.id)) + "\n")
            elif args.learn_cmd == "list":
                for entry in learn_mod.read_learnings(kb):
                    if args.status and entry["status"] != args.status:
                        continue
                    if args.repo and args.repo not in (
                            s.split("/", 1)[0] for s in entry["stories"]):
                        continue
                    print(learn_mod.compact_line(entry) if args.compact
                          else learn_mod.build_learning_line(entry))
            elif args.learn_cmd == "show":
                entry = learn_mod._find(learn_mod.read_learnings(kb), args.id)
                print(learn_mod.build_learning_line(entry))
            elif args.learn_cmd == "match":
                for lesson in args.lesson:
                    print("lesson: {}".format(lesson))
                    found = learn_mod.match_scored(kb, lesson, args.limit, args.status)
                    for entry, score in found:
                        print("  " + learn_mod.match_line(entry, score))
                    if not found:
                        print("  no match")
                    # A filtered ranking is not the one a cutoff would apply to.
                    if not args.status:
                        matchlog.log_match(lesson, found)
            elif args.learn_cmd == "scores":
                for line in matchlog.report(matchlog.read_log()):
                    print(line)
            elif args.learn_cmd == "pending":
                lines = matchlog.pending(matchlog.read_log())
                for line in lines:
                    print(line)
                return 1 if lines else 0
            elif args.learn_cmd == "skip":
                for lesson in args.lesson:
                    _note_unmatched_lesson(lesson)
                    matchlog.log_skip(lesson, args.why)
                    print("skipped: {}".format(lesson))
            elif args.learn_cmd == "prune":
                cutoff = int(config.get("prune_days") or 90)
                stale_c, stale_g = learn_mod.prune_report(kb, today, cutoff)
                print("stale candidates (last reinforced > {} days ago):".format(cutoff))
                for entry in stale_c:
                    print("  " + learn_mod.build_learning_line(entry))
                print("graduated rules ripe for demotion review:")
                for entry in stale_g:
                    print("  " + learn_mod.build_learning_line(entry))
        except ValueError as err:
            sys.stderr.write(str(err) + "\n")
            sys.exit(2)
        return 0

    return 1
