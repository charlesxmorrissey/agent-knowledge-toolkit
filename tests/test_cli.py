import io
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

from akt import config
from akt.cli import main


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kb = Path(self.tmp.name) / "knowledge"
        self.cfg = Path(self.tmp.name) / "akt-config.md"
        import os
        os.environ["AKT_CONFIG"] = str(self.cfg)

    def tearDown(self):
        import os
        os.environ.pop("AKT_CONFIG", None)
        self.tmp.cleanup()

    def _run(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(argv)
        return rc, buf.getvalue().strip()

    def _run_stderr(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            main(argv)
        return err.getvalue()

    def _git_kb(self):
        import subprocess
        for args in (["init", "-q"], ["config", "user.email", "t@t.test"],
                     ["config", "user.name", "t"], ["add", "-A"],
                     ["commit", "-q", "-m", "init"]):
            subprocess.run(["git", "-C", str(self.kb), *args], check=True)

    def _story(self, *rels):
        """Create empty story dirs so learn --story's existence check (issue #57) passes."""
        for rel in rels:
            (self.kb / "stories" / rel).mkdir(parents=True, exist_ok=True)

    def test_init_and_start_and_reindex(self):
        rc, _ = self._run(["init", str(self.kb)])
        self.assertEqual(rc, 0)
        self.assertEqual(config.get("knowledge_base_path", self.cfg), str(self.kb))

        rc, out = self._run(["start-story", "webapp", "Auth Token Refresh", "--date", "2026-06-05"])
        self.assertEqual(rc, 0)
        # issue #39: KB-relative, like recall/latest print and finish/update accept.
        self.assertEqual(out, "stories/webapp/2026-06-05-auth-token-refresh")
        self.assertTrue((self.kb / out / "story.md").exists())

        rc, out = self._run(["reindex"])
        self.assertEqual(rc, 0)
        self.assertIn("indexed", out)

    def test_open_story_skeleton_does_not_trigger_dirty_warning(self):
        # issue #45: start-story leaves its skeleton untracked until finish-story
        # commits it. That is the normal mid-story state, not a lost story.
        self._run(["init", str(self.kb)])
        self._git_kb()
        rc, rel = self._run(["start-story", "webapp", "Auth", "--date", "2026-06-05"])
        self.assertEqual(rc, 0)
        for argv in (["learn", "list", "--status", "candidate", "--compact"],
                     ["recall", "auth"], ["latest", "webapp"],
                     ["start-story", "webapp", "Second", "--date", "2026-06-06"]):
            self.assertNotIn("uncommitted", self._run_stderr(argv), argv)
        # A session handoff under the open story is still mid-story state
        # (end_session creates sessions/ on first use).
        (self.kb / rel / "sessions").mkdir()
        (self.kb / rel / "sessions" / "01.md").write_text("# Session 1\n")
        self.assertNotIn("uncommitted", self._run_stderr(["recall", "auth"]))

    def test_written_but_unfinished_story_still_warns(self):
        self._run(["init", str(self.kb)])
        self._git_kb()
        _, rel = self._run(["start-story", "webapp", "Auth", "--date", "2026-06-05"])
        (self.kb / rel / "story.md").write_text(
            "---\nrepo: webapp\nslug: auth\nsummary: distilled but never finished\n---\n"
            "## Problem\nx\n## Decisions\ny\n## Outcome\nz\n"
        )
        self.assertIn("uncommitted", self._run_stderr(["recall", "auth"]))

    def test_modified_tracked_file_still_warns(self):
        self._run(["init", str(self.kb)])
        self._git_kb()
        (self.kb / "INDEX.md").write_text("hand-edited\n")
        self.assertIn("uncommitted", self._run_stderr(["recall", "auth"]))

    def _seed_story(self, date="2026-06-05", slug="auth", summary="token refresh", keys="auth, token"):
        story = self.kb / "stories" / "webapp" / "{}-{}".format(date, slug)
        story.mkdir(parents=True)
        (story / "story.md").write_text(
            "---\nrepo: webapp\nslug: {}\nsummary: {}\nkeys: {}\n---\n## Problem\n".format(slug, summary, keys)
        )
        return story

    def test_recall_prints_paths_with_summaries(self):
        self._run(["init", str(self.kb)])
        self._seed_story()
        self._run(["reindex"])
        rc, out = self._run(["recall", "token auth"])
        self.assertEqual(rc, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "stories/webapp/2026-06-05-auth/story.md")
        self.assertEqual(lines[1], "    token refresh")

    def test_latest_prints_newest_story_for_repo(self):
        self._run(["init", str(self.kb)])
        self._seed_story(date="2026-06-05", slug="auth")
        self._seed_story(date="2026-07-01", slug="newer", summary="newer work")
        self._run(["reindex"])
        rc, out = self._run(["latest", "webapp"])
        self.assertEqual(rc, 0)
        self.assertIn("stories/webapp/2026-07-01-newer/story.md", out)
        rc, out = self._run(["latest", "nope"])
        self.assertEqual(rc, 0)
        self.assertEqual(out, "")

    def test_digest_prints_recent_stories_with_updates(self):
        self._run(["init", str(self.kb)])
        self._seed_story(date="2026-06-05", slug="auth")
        s = self._seed_story(date="2026-07-01", slug="newer", summary="newer work")
        (s / "story.md").write_text((s / "story.md").read_text() + "\n## Update — 2026-07-03\n\nfollow-up shipped\n")
        rc, out = self._run(["digest", "--since", "2026-07-01"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), [
            "stories/webapp/2026-07-01-newer/story.md",
            "    newer work",
            "    update 2026-07-03: follow-up shipped",
        ])
        rc, out = self._run(["digest", "--since", "07/01/2026"])
        self.assertEqual(rc, 2)

    def _run_stdin(self, argv, text):
        import io as _io
        import sys as _sys
        _sys.stdin = _io.StringIO(text)
        try:
            return self._run(argv)
        finally:
            _sys.stdin = _sys.__stdin__

    def test_update_story_resolves_kb_relative_path(self):
        self._run(["init", str(self.kb)])
        story = self._seed_story()
        rc, _ = self._run_stdin(
            ["update-story", "stories/webapp/2026-06-05-auth", "--stdin", "--date", "2026-06-06"],
            "KB-relative update.\n",
        )
        self.assertEqual(rc, 0)
        self.assertIn("KB-relative update.", (story / "story.md").read_text())

    def test_update_story_accepts_recall_style_story_md_path(self):
        self._run(["init", str(self.kb)])
        story = self._seed_story()
        rc, _ = self._run_stdin(
            ["update-story", "stories/webapp/2026-06-05-auth/story.md", "--stdin", "--date", "2026-06-06"],
            "Recall-style path update.\n",
        )
        self.assertEqual(rc, 0)
        self.assertIn("Recall-style path update.", (story / "story.md").read_text())

    def test_finish_story_resolves_kb_relative_path(self):
        self._run(["init", str(self.kb)])
        story = self._seed_story()
        body = (
            "---\nrepo: webapp\nslug: auth\ndate: 2026-06-05\nsummary: token refresh\nkeys: auth\n---\n"
            "## Problem\nx\n## Decisions\nx\n## Outcome\nx\n"
        )
        rc, out = self._run_stdin(
            ["finish-story", "stories/webapp/2026-06-05-auth", "--stdin"], body
        )
        self.assertEqual(rc, 0)
        self.assertIn("token refresh", (story / "story.md").read_text())

    def test_update_story_accepts_kb_dirname_prefixed_path(self):
        # issue #53: session notes carry the checkout name (knowledge/stories/...).
        self._run(["init", str(self.kb)])
        story = self._seed_story()
        rc, _ = self._run_stdin(
            ["update-story", "knowledge/stories/webapp/2026-06-05-auth/story.md",
             "--stdin", "--date", "2026-06-06"],
            "KB-dirname update.\n",
        )
        self.assertEqual(rc, 0)
        self.assertIn("KB-dirname update.", (story / "story.md").read_text())

    def test_bare_repo_named_like_kb_dir_still_resolves(self):
        # A repo called "knowledge" keeps its bare form: only <kb>/stories/ is stripped.
        self._run(["init", str(self.kb)])
        story = self.kb / "stories" / "knowledge" / "2026-06-05-same-name"
        story.mkdir(parents=True)
        (story / "story.md").write_text("---\nrepo: knowledge\nslug: same-name\n---\n## Problem\n")
        rc, _ = self._run_stdin(
            ["update-story", "knowledge/2026-06-05-same-name", "--stdin", "--date", "2026-06-06"],
            "Same-name update.\n",
        )
        self.assertEqual(rc, 0)
        self.assertIn("Same-name update.", (story / "story.md").read_text())

    def test_finish_story_resolves_unprefixed_path(self):
        self._run(["init", str(self.kb)])
        story = self._seed_story()
        body = (
            "---\nrepo: webapp\nslug: auth\ndate: 2026-06-05\nsummary: token refresh\nkeys: auth\n---\n"
            "## Problem\nx\n## Decisions\nx\n## Outcome\nx\n"
        )
        rc, _ = self._run_stdin(
            ["finish-story", "webapp/2026-06-05-auth", "--stdin"], body
        )
        self.assertEqual(rc, 0)
        self.assertIn("token refresh", (story / "story.md").read_text())

    def test_missing_story_path_exits_cleanly(self):
        self._run(["init", str(self.kb)])
        with self.assertRaises(SystemExit) as cm:
            self._run_stdin(["update-story", "stories/nope/2026-01-01-gone", "--stdin"], "x\n")
        self.assertEqual(cm.exception.code, 2)

    def test_update_story_appends_from_stdin(self):
        import io as _io
        import sys as _sys
        self._run(["init", str(self.kb)])
        story = self._seed_story()
        _sys.stdin = _io.StringIO("Rotated the refresh tokens.\n")
        try:
            rc, out = self._run(["update-story", str(story), "--stdin", "--date", "2026-06-06"])
        finally:
            _sys.stdin = _sys.__stdin__
        self.assertEqual(rc, 0)
        text = (story / "story.md").read_text()
        self.assertIn("## Update — 2026-06-06", text)
        self.assertIn("Rotated the refresh tokens.", text)

    def test_learn_add_reinforce_propose_graduate(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a", "shop/2026-07-02-b", "webapp/2026-07-03-c")
        rc, out = self._run(["learn", "add", "cm6-paste", "Verify bundle bytes after paste",
                             "--story", "webapp/2026-07-01-a"])
        self.assertEqual(rc, 0)
        self.assertIn("hits: 1", out)

        rc, out = self._run(["learn", "reinforce", "cm6-paste", "--story", "shop/2026-07-02-b"])
        self.assertEqual(rc, 0)
        self.assertNotIn("PROPOSE:", out)

        rc, out = self._run(["learn", "reinforce", "cm6-paste", "--story", "webapp/2026-07-03-c"])
        self.assertEqual(rc, 0)
        self.assertIn("PROPOSE: graduate 'cm6-paste' as GLOBAL", out)

        self.assertIn("add --core", out)

        rc, out = self._run(["learn", "graduate", "cm6-paste", "--core"])
        self.assertEqual(rc, 0)
        self.assertIn("<!-- akt: cm6-paste", out)
        self.assertIn("- Verify bundle bytes after paste", (self.kb / "AGENTS.md").read_text())

    def test_reinforce_of_a_repo_local_rule_says_its_comment_is_now_stale(self):
        # issue #92
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a", "webapp/2026-07-02-b", "webapp/2026-07-03-c")
        self._run(["learn", "add", "local", "Run the build first", "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "reinforce", "local", "--story", "webapp/2026-07-02-b"])
        self._run(["learn", "graduate", "local"])
        rc, out = self._run(["learn", "reinforce", "local", "--story", "webapp/2026-07-03-c"])
        self.assertEqual(rc, 0)
        self.assertIn("hits: 3 | status: graduated-repo", out)
        self.assertIn("(repo-local: the hit count is now 3", out)

    def test_reindex_repairs_a_stale_core_rule_hit_count(self):
        self._run(["init", str(self.kb)])
        self._global_candidate("core-rule", "Read the deploy log first")
        self._run(["learn", "graduate", "core-rule", "--core"])
        agents = self.kb / "AGENTS.md"
        agents.write_text(agents.read_text().replace("core-rule | 2 hits", "core-rule | 1 hits"))
        rc, out = self._run(["reindex"])
        self.assertEqual(rc, 0)
        self.assertIn("1 rule hit count(s) updated", out)
        self.assertIn("core-rule | 2 hits", agents.read_text())
        _, out = self._run(["reindex"])
        self.assertNotIn("rule hit count", out)

    def test_reinforce_of_a_repo_local_rule_updates_the_comment_in_the_current_repo(self):
        # issue #100
        from unittest import mock
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a", "webapp/2026-07-02-b", "webapp/2026-07-03-c")
        self._run(["learn", "add", "local", "Run the build first", "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "reinforce", "local", "--story", "webapp/2026-07-02-b"])
        self._run(["learn", "graduate", "local"])
        repo = Path(self.tmp.name) / "webapp"
        repo.mkdir()
        (repo / "CLAUDE.md").write_text("- Run the build first\n  <!-- akt: local | 2 hits -->\n")
        with mock.patch("akt.cli.gitkb.repo_root", return_value=repo):
            rc, out = self._run(["learn", "reinforce", "local", "--story", "webapp/2026-07-03-c"])
            self.assertIn("(repo-local: the hit count in CLAUDE.md is now 3, not committed)", out)
            self.assertIn("local | 3 hits", (repo / "CLAUDE.md").read_text())
            (repo / "CLAUDE.md").write_text("- Run the build first\n  <!-- akt: local | 1 hits -->\n")
            _, out = self._run(["reindex"])
            self.assertIn("1 rule hit count(s) updated in webapp (not committed)", out)
            self.assertIn("local | 3 hits", (repo / "CLAUDE.md").read_text())

    def _global_candidate(self, lid, rule):
        self._story("webapp/2026-07-01-a", "shop/2026-07-02-b")
        self._run(["learn", "add", lid, rule, "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "reinforce", lid, "--story", "shop/2026-07-02-b"])

    def test_graduate_without_core_then_recall_prints_the_rule(self):
        # issue #77
        self._run(["init", str(self.kb)])
        before = (self.kb / "AGENTS.md").read_text()
        self._global_candidate("sheet-paste", "Paste rows into a spreadsheet grid with a clipboard event")
        self._global_candidate("other", "Read the deploy log first")
        rc, out = self._run(["learn", "graduate", "sheet-paste"])
        self.assertEqual(rc, 0)
        self.assertIn("on recall", out)
        self.assertEqual((self.kb / "AGENTS.md").read_text(), before)
        rc, out = self._run(["learn", "show", "sheet-paste"])
        self.assertIn("status: graduated-recall", out)

        rc, out = self._run(["recall", "paste rows into the spreadsheet grid"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), [
            "rules that match this task (follow them):",
            "  - [sheet-paste] Paste rows into a spreadsheet grid with a clipboard event",
        ])
        rc, out = self._run(["recall", "zzz"])
        self.assertEqual(out, "")

    def test_learn_load_moves_a_rule_both_ways(self):
        self._run(["init", str(self.kb)])
        self._global_candidate("sheet-paste", "Paste rows into a spreadsheet grid")
        self._run(["learn", "graduate", "sheet-paste", "--core"])
        agents = self.kb / "AGENTS.md"
        self.assertIn("akt: sheet-paste", agents.read_text())
        rc, out = self._run(["learn", "load", "sheet-paste", "recall"])
        self.assertEqual(rc, 0)
        self.assertIn("status: graduated-recall", out)
        self.assertIn("removed from", out)
        self.assertNotIn("sheet-paste", agents.read_text())
        rc, out = self._run(["learn", "load", "sheet-paste", "core"])
        self.assertIn("status: graduated-global", out)
        self.assertIn("- Paste rows into a spreadsheet grid", agents.read_text())
        with self.assertRaises(SystemExit) as ctx:
            self._run(["learn", "load", "sheet-paste", "core"])
        self.assertEqual(ctx.exception.code, 2)

    def test_learn_story_accepts_recall_style_path(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a", "shop/2026-07-02-b")
        rc, out = self._run(["learn", "add", "x", "Rule",
                             "--story", "stories/webapp/2026-07-01-a/story.md"])
        self.assertEqual(rc, 0)
        self.assertIn("stories: webapp/2026-07-01-a", out)
        rc, out = self._run(["learn", "reinforce", "x",
                             "--story", "stories/shop/2026-07-02-b"])
        self.assertEqual(rc, 0)
        self.assertIn("shop/2026-07-02-b", out)
        self.assertNotIn("stories/shop", out)

    def test_learn_story_accepts_kb_dirname_prefixed_path(self):
        # issue #53: the ledger must hold <repo>/<date>-<slug> whatever form was pasted.
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        rc, out = self._run(["learn", "add", "y", "Rule",
                             "--story", "knowledge/stories/webapp/2026-07-01-a/story.md"])
        self.assertEqual(rc, 0)
        self.assertIn("stories: webapp/2026-07-01-a", out)
        self.assertNotIn("knowledge/stories", out)

    def test_learn_reinforce_rejects_bare_repo_name(self):
        # issue #57: a failed shell glob passed --story "heyflow/"; reinforce
        # bumped hits and wrote the bare repo name into the ledger.
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        self._run(["learn", "add", "r", "Rule", "--story", "webapp/2026-07-01-a"])
        with self.assertRaises(SystemExit) as ctx:
            self._run(["learn", "reinforce", "r", "--story", "webapp/"])
        self.assertEqual(ctx.exception.code, 2)
        line = (self.kb / "LEARNINGS.md").read_text()
        self.assertIn("hits: 1", line)
        self.assertIn("stories: webapp/2026-07-01-a\n", line)

    def test_learn_add_rejects_malformed_story_and_does_not_write(self):
        self._run(["init", str(self.kb)])
        for bad in ("webapp", "webapp/auth-fix", "webapp/2026-7-1-a", "stories/webapp"):
            with self.assertRaises(SystemExit) as ctx:
                self._run(["learn", "add", "m", "Rule", "--story", bad])
            self.assertEqual(ctx.exception.code, 2, bad)
        ledger = self.kb / "LEARNINGS.md"
        self.assertFalse(ledger.exists() and "[m]" in ledger.read_text())

    def test_learn_story_must_exist_under_stories(self):
        self._run(["init", str(self.kb)])
        err = io.StringIO()
        with self.assertRaises(SystemExit) as ctx, redirect_stderr(err):
            self._run(["learn", "add", "m", "Rule", "--story", "webapp/2026-07-01-missing"])
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("webapp/2026-07-01-missing", err.getvalue())
        self.assertIn("stories/", err.getvalue())

    def test_learn_add_accepts_flag_aliases(self):
        import subprocess
        self._run(["init", str(self.kb)])
        subprocess.run(["git", "-C", str(self.kb), "init", "-q"], check=True)
        self._story("webapp/2026-07-01-a")
        rc, out = self._run(["learn", "add", "--id", "flagged", "--rule", "Rule via flags",
                             "--story", "webapp/2026-07-01-a"])
        self.assertEqual(rc, 0)
        self.assertIn("[flagged] Rule via flags", out)
        # Regression: the KB commit message must use the merged id, not the
        # empty positional ("learn: add None").
        msg = subprocess.run(["git", "-C", str(self.kb), "log", "-1", "--format=%s"],
                             capture_output=True, text=True).stdout
        self.assertIn("learn: add flagged", msg)

    def test_learn_add_missing_rule_exits_2(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        with self.assertRaises(SystemExit) as ctx:
            self._run(["learn", "add", "only-id", "--story", "webapp/2026-07-01-a"])
        self.assertEqual(ctx.exception.code, 2)

    def test_learn_list_filters_by_status(self):
        self._run(["init", str(self.kb)])
        self._story("x/2026-07-01-a", "y/2026-07-01-b")
        self._run(["learn", "add", "a", "Rule A", "--story", "x/2026-07-01-a"])
        self._run(["learn", "add", "b", "Rule B", "--story", "y/2026-07-01-b"])
        self._run(["learn", "wont", "b"])
        rc, out = self._run(["learn", "list", "--status", "candidate"])
        self.assertEqual(rc, 0)
        self.assertIn("[a]", out)
        self.assertNotIn("[b]", out)

    def test_learn_list_filters_by_repo(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a", "shop/2026-07-01-b", "webapp/2026-07-02-c")
        self._run(["learn", "add", "a", "Rule A", "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "add", "b", "Rule B", "--story", "shop/2026-07-01-b"])
        self._run(["learn", "reinforce", "b", "--story", "webapp/2026-07-02-c"])
        rc, out = self._run(["learn", "list", "--repo", "shop"])
        self.assertEqual(rc, 0)
        self.assertIn("[b]", out)
        self.assertNotIn("[a]", out)
        # b's stories span both repos, so it shows under webapp too
        rc, out = self._run(["learn", "list", "--repo", "webapp"])
        self.assertIn("[a]", out)
        self.assertIn("[b]", out)

    def test_learn_list_compact_truncates_and_drops_stories(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        self._run(["learn", "add", "long", "R" * 100, "--story", "webapp/2026-07-01-a"])
        rc, out = self._run(["learn", "list", "--compact"])
        self.assertEqual(rc, 0)
        self.assertIn("R" * 79 + "…", out)
        self.assertNotIn("R" * 80, out)
        self.assertNotIn("webapp/2026-07-01-a", out)

    def test_learn_show_prints_full_line(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        self._run(["learn", "add", "long", "R" * 100, "--story", "webapp/2026-07-01-a"])
        rc, out = self._run(["learn", "show", "long"])
        self.assertEqual(rc, 0)
        self.assertIn("R" * 100, out)
        self.assertIn("webapp/2026-07-01-a", out)

    def test_learn_match_prints_a_block_per_lesson(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        self._run(["learn", "add", "quote-yaml", "Quote a YAML value that holds a colon",
                   "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "add", "sort-keys", "Use portable sort keys in a script",
                   "--story", "webapp/2026-07-01-a"])
        rc, out = self._run(["learn", "match", "yaml colon broke the parser", "zzz"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), [
            "lesson: yaml colon broke the parser",
            "  - [quote-yaml] Quote a YAML value that holds a colon | hits: 1 | status: candidate | score: 2.0",
            "lesson: zzz",
            "  no match",
        ])
        # the printed id goes straight into reinforce
        self.assertNotIn("webapp/2026-07-01-a", out)

    def test_learn_match_logs_scores_outside_the_knowledge_base(self):
        import json
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        self._run(["learn", "add", "quote-yaml", "Quote a YAML value that holds a colon",
                   "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "add", "sort-keys", "Use portable sort keys in a script",
                   "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "match", "yaml colon broke the parser", "zzz"])
        self._run(["learn", "reinforce", "quote-yaml", "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "add", "new-one", "A lesson with no match", "--story", "webapp/2026-07-01-a"])
        log = self.cfg.parent / "akt-match-log.jsonl"
        self.assertNotIn(self.kb, log.parents)
        records = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual([(r["op"], r.get("id") or r.get("lesson")) for r in records], [
            ("add", "quote-yaml"), ("add", "sort-keys"),
            ("match", "yaml colon broke the parser"), ("match", "zzz"),
            ("reinforce", "quote-yaml"), ("add", "new-one"),
        ])
        self.assertEqual(records[2]["results"], [["quote-yaml", 2.0]])
        self.assertEqual(records[3]["results"], [])
        rc, out = self._run(["learn", "scores"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines(), [
            "true matches (a result id was reinforced after the match): 1",
            "  2.0  [quote-yaml]  yaml colon broke the parser",
            "no match (the lesson was added as a new entry): 1",
            "  0.0  [-]  zzz",
            "lowest true match: 2.0 | highest loose result: 0.0",
        ])

    def test_learn_add_lesson_pairs_the_add_when_another_lesson_is_dropped(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        self._run(["learn", "add", "quote-yaml", "Quote a YAML value that holds a colon",
                   "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "match", "yaml colon broke the parser", "a dropped lesson", "zzz"])
        self._run(["learn", "reinforce", "quote-yaml", "--story", "webapp/2026-07-01-a"])
        err = self._run_stderr(["learn", "add", "new-one", "A lesson with no match",
                                "--story", "webapp/2026-07-01-a", "--lesson", "zzz"])
        self.assertNotIn("note:", err)
        rc, out = self._run(["learn", "scores"])
        self.assertEqual(out.splitlines(), [
            "true matches (a result id was reinforced after the match): 1",
            "  2.0  [quote-yaml]  yaml colon broke the parser",
            "no match (the lesson was added as a new entry): 1",
            "  0.0  [-]  zzz",
            "unresolved (no reinforce, add or skip names the lesson): 1",
            "lowest true match: 2.0 | highest loose result: 0.0",
        ])

    def test_learn_pending_lists_dropped_lessons_until_each_has_an_action(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        self._run(["learn", "add", "quote-yaml", "Quote a YAML value that holds a colon",
                   "--story", "webapp/2026-07-01-a"])
        self._run(["learn", "add", "sort-keys", "Use portable sort keys in a script",
                   "--story", "webapp/2026-07-01-a"])
        self.assertEqual(self._run(["learn", "pending"]), (0, ""))
        self._run(["learn", "match", "yaml colon broke the parser", "a dropped lesson",
                   "keys that sort the same on each machine"])
        self._run(["learn", "reinforce", "quote-yaml", "--story", "webapp/2026-07-01-a"])
        rc, out = self._run(["learn", "pending"])
        self.assertEqual(rc, 1)
        self.assertEqual([l for l in out.splitlines() if l.startswith("pending: ")], [
            "pending: a dropped lesson", "pending: keys that sort the same on each machine"])
        rc, out = self._run(["learn", "skip", "a dropped lesson", "--why", "one-off"])
        self.assertEqual((rc, out.strip()), (0, "skipped: a dropped lesson"))
        err = self._run_stderr(["learn", "reinforce", "quote-yaml", "--story", "webapp/2026-07-01-a",
                                "--lesson", "keys that sort the same on each machine"])
        self.assertNotIn("note:", err)
        self.assertEqual(self._run(["learn", "pending"]), (0, ""))
        rc, out = self._run(["learn", "scores"])
        self.assertIn("skipped (learn skip): 1", out.splitlines())
        self.assertNotIn("unresolved", out)

    def test_learn_skip_of_a_lesson_that_was_not_matched_prints_a_note(self):
        self._run(["init", str(self.kb)])
        self._run(["learn", "match", "zzz"])
        err = self._run_stderr(["learn", "skip", "reworded"])
        self.assertIn("note: --lesson is not a lesson from the last", err)

    def test_learn_add_lesson_that_was_not_matched_prints_a_note_and_still_adds(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        self._run(["learn", "match", "zzz"])
        err = self._run_stderr(["learn", "add", "new-one", "A lesson", "--story",
                                "webapp/2026-07-01-a", "--lesson", "reworded"])
        self.assertIn("note: --lesson is not a lesson from the last `akt learn match` run", err)
        rc, out = self._run(["learn", "show", "new-one"])
        self.assertEqual(rc, 0)

    def test_learn_match_with_a_status_filter_is_not_logged(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a")
        self._run(["learn", "match", "yaml colon", "--status", "candidate"])
        self.assertFalse((self.cfg.parent / "akt-match-log.jsonl").exists())

    def test_a_failed_reinforce_is_not_logged(self):
        self._run(["init", str(self.kb)])
        with self.assertRaises(SystemExit):
            self._run_stderr(["learn", "reinforce", "nope", "--story", "webapp/2026-07-01-a"])
        self.assertFalse((self.cfg.parent / "akt-match-log.jsonl").exists())

    def test_learn_merge_prints_the_kept_line_and_commits(self):
        self._run(["init", str(self.kb)])
        self._story("webapp/2026-07-01-a", "shop/2026-07-02-b", "api/2026-07-03-c")
        self._run(["learn", "add", "keep", "Quote a YAML value", "--story", "webapp/2026-07-01-a",
                   "--date", "2026-07-01"])
        self._run(["learn", "reinforce", "keep", "--story", "shop/2026-07-02-b",
                   "--date", "2026-07-02"])
        self._run(["learn", "add", "drop", "YAML colons need quotes", "--story", "api/2026-07-03-c",
                   "--date", "2026-07-03"])
        self._git_kb()
        rc, out = self._run(["learn", "merge", "keep", "drop"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines()[0],
                         "- [keep] Quote a YAML value | hits: 3 | status: candidate | last: 2026-07-03"
                         " | stories: webapp/2026-07-01-a, shop/2026-07-02-b, api/2026-07-03-c")
        self.assertIn("PROPOSE: graduate 'keep' as GLOBAL", out.splitlines()[1])
        import subprocess
        log = subprocess.run(["git", "-C", str(self.kb), "log", "-1", "--format=%s"],
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(log, "learn: merge drop into keep")
        rc, out = self._run(["learn", "list"])
        self.assertNotIn("[drop]", out)

    def test_learn_merge_unknown_id_exits_2(self):
        self._run(["init", str(self.kb)])
        with self.assertRaises(SystemExit) as ctx:
            self._run_stderr(["learn", "merge", "nope", "also-nope"])
        self.assertEqual(ctx.exception.code, 2)

    def test_learn_show_unknown_id_exits_2(self):
        self._run(["init", str(self.kb)])
        with self.assertRaises(SystemExit) as ctx:
            self._run(["learn", "show", "nope"])
        self.assertEqual(ctx.exception.code, 2)

    def test_learn_add_invalid_date_exits_2_and_no_write(self):
        self._run(["init", str(self.kb)])
        self._story("a/2026-07-01-b")
        with self.assertRaises(SystemExit) as ctx:
            self._run(["learn", "add", "x", "Rule", "--story", "a/2026-07-01-b",
                       "--date", "07/30/2026"])
        self.assertEqual(ctx.exception.code, 2)
        ledger = self.kb / "LEARNINGS.md"
        if ledger.exists():
            self.assertNotIn("x", ledger.read_text())

    def test_start_story_names_required_sections_on_stderr(self):
        # issue #96: a finish-story body with its own headings failed and cost a
        # full rewrite. The path stays alone on stdout so it still pipes.
        self._run(["init", str(self.kb)])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(["start-story", "webapp", "Auth", "--date", "2026-06-05"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().strip(), "stories/webapp/2026-06-05-auth")
        self.assertIn(
            "finish-story needs these sections in the body: ## Problem, ## Decisions, ## Outcome",
            err.getvalue())

    def test_start_story_invalid_date_exits_2_and_writes_nothing(self):
        # issue #60: a slash date nested the story three levels deep, out of
        # reach of reindex/latest/digest. Same guard learn add and digest use.
        self._run(["init", str(self.kb)])
        with self.assertRaises(SystemExit) as ctx:
            self._run_stderr(["start-story", "webapp", "Auth", "--date", "10/31/2026"])
        self.assertEqual(ctx.exception.code, 2)
        self.assertFalse((self.kb / "stories" / "webapp").exists())

    def test_start_story_invalid_date_message_names_the_flag(self):
        self._run(["init", str(self.kb)])
        buf = io.StringIO()
        with redirect_stderr(buf), self.assertRaises(SystemExit):
            main(["start-story", "webapp", "Auth", "--date", "2026-7-1"])
        self.assertIn("--date must be YYYY-MM-DD", buf.getvalue())

    def test_update_story_invalid_date_exits_2_and_leaves_story_unchanged(self):
        # issue #60: '## Update — 10/31/2026' never matched the digest regex.
        self._run(["init", str(self.kb)])
        _, sp = self._run(["start-story", "webapp", "Auth", "--date", "2026-06-05"])
        before = (self.kb / sp / "story.md").read_text()
        import sys
        buf = io.StringIO()
        sys.stdin = io.StringIO("some update")
        try:
            with redirect_stderr(buf), self.assertRaises(SystemExit) as ctx:
                main(["update-story", sp, "--stdin", "--date", "10/31/2026"])
        finally:
            sys.stdin = sys.__stdin__
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--date must be YYYY-MM-DD", buf.getvalue())
        self.assertEqual((self.kb / sp / "story.md").read_text(), before)
    def test_start_story_non_ascii_title_roundtrips_through_finish_story(self):
        # issue #59: slugify("日本語") was "", so the story dir was `<date>-`
        # and finish-story failed on the missing slug forever.
        import sys
        self._run(["init", str(self.kb)])
        rc, sp = self._run(["start-story", "webapp", "日本語", "--date", "2026-06-05"])
        self.assertEqual(rc, 0)
        self.assertRegex(sp, r"^stories/webapp/2026-06-05-title-[0-9a-f]{8}$")
        self.assertIn("日本語", (self.kb / sp / "story.md").read_text())  # title kept verbatim
        body = "## Problem\nx\n\n## Decisions\ny\n\n## Outcome\nz\n"
        sys.stdin = io.StringIO(body)
        try:
            rc, line = self._run(["finish-story", sp, "--stdin", "--summary", "s"])
        finally:
            sys.stdin = sys.__stdin__
        self.assertEqual(rc, 0)
        self.assertRegex(line, r"^- \[webapp/title-[0-9a-f]{8}\] s \| keys:  \| stories/webapp/2026-06-05-title-")

    def test_learn_unknown_id_exits_2(self):
        self._run(["init", str(self.kb)])
        with self.assertRaises(SystemExit) as ctx:
            self._run(["learn", "graduate", "nope"])
        self.assertEqual(ctx.exception.code, 2)

    def test_learn_prune_prints_sections(self):
        self._run(["init", str(self.kb)])
        self._story("x/2026-01-01-a")
        self._run(["learn", "add", "old", "Old rule", "--story", "x/2026-01-01-a",
                   "--date", "2026-01-01"])
        rc, out = self._run(["learn", "prune"])
        self.assertEqual(rc, 0)
        self.assertIn("stale candidates", out)
        self.assertIn("[old]", out)

    def test_finish_story_keys_flag_fills_frontmatter(self):
        # issue #43
        self._run(["init", str(self.kb)])
        story = self._seed_story()
        body = "---\nsummary: token refresh\n---\n## Problem\nx\n## Decisions\nx\n## Outcome\nx\n"
        rc, _ = self._run_stdin(
            ["finish-story", "webapp/2026-06-05-auth", "--stdin", "--keys", "auth,token"], body
        )
        self.assertEqual(rc, 0)
        self.assertIn("keys: auth, token", (story / "story.md").read_text())

    def test_finish_story_summary_flag_with_stdin_is_one_call(self):
        # issue #51
        self._run(["init", str(self.kb)])
        story = self._seed_story(summary="", keys="")
        body = "## Problem\nx\n## Decisions\nx\n## Outcome\nx\n"
        rc, out = self._run_stdin(
            ["finish-story", "webapp/2026-06-05-auth", "--stdin",
             "--summary", "token refresh", "--keys", "auth,token"], body
        )
        self.assertEqual(rc, 0)
        self.assertIn("[webapp/auth]", out)
        text = (story / "story.md").read_text()
        self.assertIn("summary: token refresh", text)
        self.assertIn("keys: auth, token", text)

    def test_finish_story_without_keys_indexes_and_warns(self):
        # issue #43: missing keys is a warning on stderr, not a half-written story.
        import io as _io
        from contextlib import redirect_stderr
        self._run(["init", str(self.kb)])
        self._seed_story(keys="")
        body = "---\nsummary: token refresh\n---\n## Problem\nx\n## Decisions\nx\n## Outcome\nx\n"
        err = _io.StringIO()
        with redirect_stderr(err):
            rc, out = self._run_stdin(
                ["finish-story", "webapp/2026-06-05-auth", "--stdin"], body
            )
        self.assertEqual(rc, 0)
        self.assertIn("[webapp/auth]", out)
        self.assertIn("no keys", err.getvalue())

    def test_start_story_keys_flag_seeds_skeleton(self):
        self._run(["init", str(self.kb)])
        rc, out = self._run(["start-story", "webapp", "Auth", "--date", "2026-06-05",
                             "--keys", "auth, token"])
        self.assertEqual(rc, 0)
        self.assertIn("keys: auth, token", (self.kb / out / "story.md").read_text())

    def test_end_session_commits_the_handoff(self):
        # Issue #48: end-session wrote sessions/NN.md but, unlike its siblings
        # (finish-story, update-story, learn add), never committed it, so the
        # handoff sat untracked after the session it was meant to outlive.
        import subprocess
        self._run(["init", str(self.kb)])
        self._git_kb()
        _, story = self._run(["start-story", "webapp", "Handoff", "--date", "2026-06-05"])
        rc, out = self._run_stdin(["end-session", story], "State: midway\nNext: y\n")
        self.assertEqual(rc, 0)
        self.assertTrue((self.kb / story / "sessions" / "01.md").is_file())
        status = subprocess.run(["git", "-C", str(self.kb), "status", "--porcelain"],
                                capture_output=True, text=True).stdout
        self.assertEqual(status, "", "handoff left uncommitted: " + status)
        msg = subprocess.run(["git", "-C", str(self.kb), "log", "-1", "--format=%s"],
                             capture_output=True, text=True).stdout
        self.assertIn("session: webapp/2026-06-05-handoff", msg)


if __name__ == "__main__":
    unittest.main()
