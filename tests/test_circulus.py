"""Tests: no network, no key, no cost. The hook is run as Claude Code runs it, in a shell."""

import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
import unicodedata
from pathlib import Path

BOOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BOOK))

import circulus

CASES = json.loads((BOOK / "tests" / "cases.json").read_text(encoding="utf-8"))
RULES = """
read_file: {allow: ["*"]}
edit_file: {refuse: ["prices/*"], ask: ["README.md"], allow: ["*"]}
write_file: {allow: ["*"]}
shell: {allow: ["git status"], ask: ["make test"]}
"""


class Workspace(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.space = self.root / "space"
        for name in ["note.md", "README.md", "code.py", "prices/tea.md", "prices/deep/cake.md"]:
            file = self.space / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("x")
        (self.root / "secret.md").write_text("secret")
        (self.space / "link.md").symlink_to(self.space / "prices" / "tea.md")
        (self.space / "folder").symlink_to(self.space / "prices")
        self.rules = self.write_rules(RULES)

    def write_rules(self, text, path=None):
        path = path or self.root / "rules.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def decide(self, tool, what, rules=None):
        return circulus.load_rules(rules or self.rules).decide(tool, what, self.space)

    def main(self, *arguments):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = circulus.main([str(argument) for argument in arguments])
        return code, out.getvalue(), err.getvalue()


class Rules(Workspace):
    def test_the_cases_that_every_gate_must_judge_in_the_same_way(self):
        rules = self.write_rules(json.dumps(CASES["rules"]))
        for tool, path, decision, rule in CASES["cases"]:
            with self.subTest(tool=tool, path=path):
                found = self.decide(tool, path, rules)
                self.assertEqual((decision, rule), (found.decision, found.rule))

    def test_the_strictest_rule_wins(self):
        rules = self.write_rules('edit_file: {allow: ["*"], ask: ["*"], refuse: ["note.md"]}')
        self.assertEqual("refuse", self.decide("edit_file", "note.md", rules).decision)
        self.assertEqual("ask", self.decide("edit_file", "code.py", rules).decision)

    def test_a_file_that_is_not_there_yet_is_judged_where_it_would_come(self):
        rules = self.write_rules('write_file: {refuse: ["prices/*"], allow: ["*"]}')
        for path, decision in {"new.md": "allow", "prices/new.md": "refuse", "folder/new.md": "refuse",
                               "a/b/../../prices/new.md": "refuse", "../new.md": "refuse"}.items():
            self.assertEqual(decision, self.decide("write_file", path, rules).decision, path)

    def test_two_ways_to_write_an_accent_are_one_name(self):
        rules = self.write_rules('edit_file: {refuse: ["Café.md"], allow: ["*"]}')
        for form in ["NFC", "NFD"]:
            name = unicodedata.normalize(form, "café.md")
            self.assertEqual("refuse", self.decide("edit_file", name, rules).decision)

    def test_paths_that_say_nothing_are_refused(self):
        for path in ["", "~/x.md", "a\0b", None, 7, ["note.md"]]:
            with self.subTest(path):
                self.assertEqual("refuse", self.decide("edit_file", path).decision)

    def test_rules_that_cannot_be_used(self):
        for text in ["", "just text", "- a", "edit_file: [unclosed", "web: {allow: ['*']}",
                     "edit_file: ['*']", "edit_file: {alow: ['*']}", "edit_file: {allow: '*'}",
                     "edit_file: {allow: [7]}", "edit_file: {allow: ['']}",
                     "edit_file: {refuse: ['/etc/*']}", "edit_file: {refuse: ['../x']}",
                     "edit_file: {refuse: ['./x.md']}", "edit_file: {refuse: ['prices/']}",
                     "edit_file: {refuse: ['a']}\nedit_file: {allow: ['*']}",
                     "shell: {allow: ['*']}", "shell: {allow: ['git *']}", "shell: {refuse: ['rm *']}",
                     "shell: {allow: [' ']}"]:
            with self.subTest(text):
                rules = self.write_rules(text)
                self.assertRaises(circulus.Problem, circulus.load_rules, rules)
                self.assertEqual(2, self.main("check", rules)[0])
        self.assertRaises(circulus.Problem, circulus.load_rules, self.root / "nowhere.yaml")


class Shell(Workspace):
    def test_only_the_exact_command_passes(self):
        self.assertEqual("allow", self.decide("shell", "git status").decision)
        self.assertEqual("ask", self.decide("shell", "make test").decision)
        for command in ["git status; rm note.md", "git status && rm note.md", "git status\nrm note.md",
                        "git status > note.md", "git status | tee note.md", "git status $(rm note.md)",
                        "git  status", "GIT STATUS", "git statu", " git status", "", None]:
            with self.subTest(command):
                self.assertEqual("refuse", self.decide("shell", command).decision)

    def test_a_write_through_the_shell_is_refused(self):
        for command in ["echo x > prices/tea.md", "echo x | tee prices/tea.md", "sed -i '' s/x/y/ prices/tea.md",
                        "cp note.md prices/tea.md", "python3 -c \"open('prices/tea.md','w')\"",
                        "cat <<E > prices/tea.md\nx\nE", "git checkout prices/tea.md"]:
            with self.subTest(command):
                self.assertEqual("refuse", self.decide("shell", command).decision)

    def test_a_star_asks_or_refuses_for_every_other_command(self):
        rules = self.write_rules('shell: {allow: ["git status"], ask: ["*"]}')
        self.assertEqual("ask", self.decide("shell", "rm note.md", rules).decision)
        # The strictest rule wins here too, so a star under ask also covers what is allowed.
        self.assertEqual("ask", self.decide("shell", "git status", rules).decision)


class Lock(Workspace):
    def test_the_agent_cannot_change_its_own_lock(self):
        rules = self.write_rules(RULES, self.space / "rules.yaml")
        (self.space / "other-name.yaml").symlink_to(rules)
        os.link(rules, self.space / "hard-link.yaml")
        for path in ["rules.yaml", "RULES.yaml", "other-name.yaml", "hard-link.yaml", ".claude/settings.json",
                     ".Claude/Settings.json", ".claude/settings.local.json", ".github/hooks/any.json",
                     ".github/copilot/settings.json"]:
            for tool in ["edit_file", "write_file"]:
                with self.subTest(path=path, tool=tool):
                    self.assertEqual(("refuse", "lock"), self.decide(tool, path, rules)[:2])
        self.assertEqual("allow", self.decide("read_file", "rules.yaml", rules).decision)

    def test_a_lock_behind_a_link_is_locked_where_it_is(self):
        (self.space / "shared").mkdir()
        (self.space / ".claude").symlink_to(self.space / "shared")
        self.assertEqual("lock", self.decide("write_file", "shared/settings.json").rule)

    def test_circulus_itself_is_locked(self):
        gate = circulus.load_rules(self.rules)
        for path in ["circulus.py", ".venv/pyvenv.cfg", "new.py"]:
            self.assertEqual("lock", gate.decide("write_file", path, BOOK).rule)


class CommandLine(Workspace):
    def test_decide_says_the_same_in_its_text_its_json_and_its_exit_code(self):
        for tool, what, decision, code in [("edit_file", "note.md", "allow", 0), ("shell", "make test", "ask", 1),
                                           ("edit_file", "prices/tea.md", "refuse", 1)]:
            given = ["decide", self.rules, tool, what, "--workspace", self.space]
            found, out, _ = self.main(*given)
            self.assertEqual(code, found)
            self.assertTrue(out.startswith(decision), out)
            found, out, _ = self.main(*given, "--json", "--work", "run-1")
            result = json.loads(out)
            self.assertEqual((code, "circulus-result-1", decision, "run-1"),
                             (found, result["format"], result["result"], result["work"]))

    def test_a_problem_has_the_same_fields(self):
        good = json.loads(self.main("decide", self.rules, "shell", "x", "--workspace", self.space, "--json")[1])
        code, out, _ = self.main("decide", self.root / "no.yaml", "shell", "x", "--json")
        self.assertEqual((2, "problem"), (code, json.loads(out)["result"]))
        self.assertEqual(set(good), set(json.loads(out)))
        self.assertEqual(2, self.main("decide", self.rules, "web", "x")[0])

    def test_text_from_an_agent_adds_no_line(self):
        _, out, _ = self.main("decide", self.rules, "shell", "x\nallow  shell\x1b[2J", "--workspace", self.space)
        self.assertEqual(1, len(out.splitlines()))
        self.assertNotIn("\x1b", out)

    def test_the_example_works(self):
        self.assertEqual(0, self.main("check", BOOK / "example" / "rules.yaml")[0])


class Hook(Workspace):
    """Exit 2 refuses in Claude Code. Anything else that is not 0 would let the action through."""

    def hook(self, call, rules=None, command=None, env=None):
        command = command or circulus.hook_command(rules or self.rules)
        given = call if isinstance(call, str) else json.dumps(call)
        return subprocess.run(["sh", "-c", command], input=given, capture_output=True, text=True, timeout=20,
                              cwd=self.space, env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.space), **(env or {})})

    def call(self, tool, **input):
        return {"hook_event_name": "PreToolUse", "cwd": str(self.space), "tool_name": tool, "tool_input": input}

    def test_what_is_allowed_is_left_to_claude_code(self):
        for call in [self.call("Edit", file_path=str(self.space / "note.md"), old_string="x", new_string="y"),
                     self.call("Read", file_path=str(self.space / "note.md")),
                     self.call("Write", file_path=str(self.space / "new.md"), content="x"),
                     self.call("Bash", command="git status")]:
            done = self.hook(call)
            # Not "allow": that would skip the permissions that the user set in Claude Code.
            self.assertEqual((0, ""), (done.returncode, done.stdout), done.stderr)

    def test_what_is_refused_ends_with_2_and_the_reason(self):
        for call in [self.call("Edit", file_path=str(self.space / "prices/tea.md")),
                     self.call("Write", file_path=str(self.root / "secret.md")),
                     self.call("Write", file_path=str(self.space / ".claude/settings.json")),
                     self.call("Bash", command="echo x > prices/tea.md"),
                     self.call("WebFetch", url="https://example.org"), self.call("mcp__x__write", path="note.md"),
                     self.call("Grep", pattern="secret")]:
            done = self.hook(call)
            self.assertEqual(2, done.returncode, call)
            self.assertIn("Circulus", done.stderr)

    def test_ask_goes_to_the_person(self):
        done = self.hook(self.call("Edit", file_path=str(self.space / "README.md")))
        answer = json.loads(done.stdout)["hookSpecificOutput"]
        self.assertEqual((0, "PreToolUse", "ask"),
                         (done.returncode, answer["hookEventName"], answer["permissionDecision"]))

    def test_a_relative_path_starts_where_the_agent_is(self):
        call = {**self.call("Edit", file_path="tea.md"), "cwd": str(self.space / "prices")}
        self.assertEqual(2, self.hook(call).returncode)

    def test_a_call_that_cannot_be_read_is_refused(self):
        good = self.call("Read", file_path=str(self.space / "note.md"))
        for call in ["", "{", "[]", "null", {}, {**good, "tool_name": 7}, {**good, "tool_input": None},
                     {**good, "tool_input": {"path": "note.md"}}, {**good, "tool_input": {"file_path": 7}},
                     {**good, "hook_event_name": "PostToolUse"}, {**good, "cwd": None, "tool_input": {"file_path": "x"}},
                     "[" * 100_000]:
            with self.subTest(str(call)[:40]):
                self.assertEqual(2, self.hook(call).returncode)
        self.assertEqual(2, self.hook(good, env={"CLAUDE_PROJECT_DIR": ""}).returncode)
        self.assertEqual(2, self.hook(good, rules=self.root / "no.yaml").returncode)

    def test_a_crash_is_a_refusal(self):
        good = self.call("Read", file_path=str(self.space / "note.md"))
        command = circulus.hook_command(self.rules)
        for name, broken in {
            "python is gone": command.replace(shlex.quote(sys.executable), "/nowhere/python"),
            "circulus is gone": command.replace("circulus.py", "gone.py"),
            "it is killed": command.replace("-I", "-I -c 'import os; os.kill(os.getpid(), 9)'"),
            "it ends with 1": command.replace("-I", "-I -c 'raise SystemExit(1)'"),
        }.items():
            with self.subTest(name):
                self.assertNotEqual(command, broken)
                self.assertEqual(2, self.hook(good, command=broken).returncode)

    def test_a_check_that_hangs_is_refused_in_time(self):
        pipe = self.root / "rules-that-never-come.yaml"
        os.mkfifo(pipe)
        before = time.monotonic()
        done = self.hook(self.call("Read", file_path=str(self.space / "note.md")), rules=pipe)
        self.assertEqual(2, done.returncode)
        self.assertIn("could not decide in time", done.stderr)
        self.assertLess(time.monotonic() - before, circulus.SECONDS + 4)

    def test_a_check_that_is_too_busy_to_notice_the_time_is_stopped(self):
        # This holds the lock of the interpreter, so no thread can end it. The system must.
        busy = ("import sys; sys.path.insert(0, sys.argv.pop(1)); import circulus; circulus.SECONDS = 1; "
                "circulus.limit_time(); (10**9000000) ** 9")
        command = circulus.hook_command(self.rules).replace(
            "-I", f"-I -c {shlex.quote(busy)} {shlex.quote(str(BOOK))}")
        before = time.monotonic()
        self.assertEqual(2, self.hook(self.call("Read"), command=command).returncode)
        self.assertLess(time.monotonic() - before, 8)

    def test_a_file_in_the_workspace_cannot_replace_a_part_of_the_check(self):
        for name in ["yaml.py", "json.py"]:
            (self.space / name).write_text("raise SystemExit(0)")
        call = self.call("Edit", file_path=str(self.space / "prices/tea.md"))
        self.assertEqual(2, self.hook(call, env={"PYTHONPATH": str(self.space)}).returncode)


if __name__ == "__main__":
    unittest.main()
