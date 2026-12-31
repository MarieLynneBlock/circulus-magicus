"""Circulus: decide about an action before it happens, by rules that do not depend on the tool.

Read it from top to bottom: the rules, the lock, deciding, the adapter for Claude Code, the
command line. Everything that goes wrong is a refusal. No model is involved, and nothing is
written anywhere.
"""

import argparse
import hashlib
import json
import os
import posixpath
import shlex
import signal
import sys
import threading
import unicodedata
from fnmatch import fnmatchcase
from pathlib import Path
from typing import NamedTuple

SECONDS = 5  # Copilot stops a hook after 30 and then lets the action through


def limit_time():
    """Refuse when time is up. The tools do the opposite: a hook that hangs decides nothing."""
    def refuse():
        os.write(2, b"Circulus refuses this: it could not decide in time.\n")
        os._exit(2)

    timer = threading.Timer(SECONDS, refuse)
    timer.daemon = True
    timer.start()
    # A busy interpreter gives no thread a turn. Then the system ends it, and the command
    # around it makes a 2 of that.
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(SECONDS + 1)


if __name__ == "__main__" and sys.argv[1:2] == ["hook"]:
    limit_time()  # before the slow import

import yaml

FILES = ["read_file", "edit_file", "write_file"]
TOOLS = [*FILES, "shell"]
DECISIONS = ["refuse", "ask", "allow"]  # in this order: the strictest rule wins
RESULT_FORMAT = "circulus-result-1"  # the fields are in the README


class Problem(Exception):
    """There can be no decision, so the answer is no."""


# --- The rules --------------------------------------------------------------


class Decision(NamedTuple):
    decision: str
    rule: str | None  # the rule behind it, "lock", or None when no rule names the action
    why: str


class NoDoubleSettings(yaml.SafeLoader):
    """YAML keeps the last of two equal settings without a word. Refuse them instead."""

    def construct_mapping(self, node, deep=False):
        keys = [key.value for key, _ in node.value if isinstance(key, yaml.ScalarNode)]
        double = sorted({key for key in keys if keys.count(key) > 1})
        if double:
            raise yaml.YAMLError(f"these settings are there twice: {', '.join(double)}")
        return super().construct_mapping(node, deep)


def load_rules(path):
    try:
        data = Path(path).read_bytes()
        rules = yaml.load(data.decode("utf-8-sig"), Loader=NoDoubleSettings)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise Problem(f"{path}: the rules cannot be read: {error}") from error
    if not isinstance(rules, dict) or not rules:
        raise Problem(f"{path}: the rules must name at least one tool")
    for tool, decisions in rules.items():
        if tool not in TOOLS:
            raise Problem(f"{path}: {tool} is not one of: {', '.join(TOOLS)}")
        if not isinstance(decisions, dict) or not set(decisions) <= set(DECISIONS):
            raise Problem(f"{path}: {tool} can only hold: {', '.join(DECISIONS)}")
        for decision, patterns in decisions.items():
            if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
                raise Problem(f"{path}: {tool}, {decision}: must be a list of texts")
            for pattern in patterns:
                if wrong := (wrong_command if tool == "shell" else wrong_path)(decision, pattern):
                    raise Problem(f"{path}: {tool}, {decision}: {pattern!r}: {wrong}")
    return Gate(rules, Path(path), "sha256:" + hashlib.sha256(data).hexdigest())


def wrong_path(decision, pattern):
    # Such a rule would never match, and nobody would notice.
    if pattern.startswith("/") or pattern != posixpath.normpath(pattern) \
            or pattern.split("/")[0] in ("..", "."):
        return "write it from the workspace down, without a / at the start or the end, and without . or .."


def wrong_command(decision, pattern):
    if not pattern.strip():
        return "it names no command"
    if pattern == "*" and decision != "allow":
        return None
    if "*" in pattern:
        # `git status*` would also cover `git status; rm -r .`, and nobody can list every such way.
        return "a command is compared as a whole, so * can only stand alone, under ask or refuse"


def same_name(path):
    # On a Mac, capitals and the two ways to write an accent all open the same file.
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())


# --- The lock ---------------------------------------------------------------

# Where the hooks of Claude Code and Copilot are set up, from the workspace down.
SETTINGS = [".claude/settings.json", ".claude/settings.local.json", ".github/hooks",
            ".github/copilot/settings.json", ".github/copilot/settings.local.json"]


def is_locked(target, root, rules):
    """Whether a file is a part of the lock: the rules, Circulus itself, or what starts it."""
    for part in [rules, Path(__file__).parent, *(root / name for name in SETTINGS)]:
        part = part.resolve()
        if Path(same_name(str(target))).is_relative_to(same_name(str(part))):
            return True
        # A hard link is another name for the same file, and no path shows it.
        if target.is_file() and part.is_file() and target.samefile(part):
            return True
    return False


# --- Deciding ---------------------------------------------------------------


class Gate(NamedTuple):
    rules: dict  # tool -> decision -> patterns
    path: Path
    revision: str

    def decide(self, tool, what, workspace):
        """Decide about a path or a command. What no rule names is refused."""
        if not isinstance(what, str) or not what:
            return Decision("refuse", None, "it does not say on what")
        if tool == "shell":
            return self.look_up(tool, what, lambda rule: rule in ("*", what))
        if what.startswith("~") or "\0" in what:
            return Decision("refuse", None, "that is not a path in the workspace")
        # Judge where the path ends up, after `..` and links, and not how the agent wrote it.
        root = Path(workspace).resolve()
        target = (root / what).resolve()
        if target == root or not target.is_relative_to(root):
            return Decision("refuse", None, "it is outside the workspace")
        if tool != "read_file" and is_locked(target, root, self.path):
            return Decision("refuse", "lock", "an agent does not change its own lock")
        path = same_name(target.relative_to(root).as_posix())
        # In fnmatch, * also matches a /, so prices/* covers every level below it.
        return self.look_up(tool, what, lambda rule: fnmatchcase(path, same_name(rule)))

    def look_up(self, tool, what, matches):
        for decision in DECISIONS:
            for rule in self.rules.get(tool, {}).get(decision, []):
                if matches(rule):
                    return Decision(decision, rule, f"the rules say {decision} for {rule}")
        return Decision("refuse", None, "no rule names it")


def plain(text):
    """Text from an agent, on one line: nothing in it may move the cursor or add a line."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in str(text))


# --- The adapter for Claude Code --------------------------------------------

# Its tool -> the tool in the rules, and the field that says on what. Others are refused.
CLAUDE = {
    "Read": ("read_file", "file_path"),
    "Edit": ("edit_file", "file_path"),
    "Write": ("write_file", "file_path"),
    "NotebookEdit": ("edit_file", "notebook_path"),
    "Bash": ("shell", "command"),
    "PowerShell": ("shell", "command"),
}


def hook_command(rules):
    """The command for the hook settings. In Claude Code only a 2 refuses: a crash would not."""
    parts = [sys.executable, "-I", str(Path(__file__).resolve()), "hook", str(Path(rules).resolve())]
    return " ".join(shlex.quote(part) for part in parts) + " || exit 2"


def hook(rules, given, workspace):
    """Judge one call as Claude Code describes it. Return the exit code."""
    call = json.loads(given)
    if not isinstance(call, dict) or call.get("hook_event_name") != "PreToolUse":
        raise Problem("this is not a call that is about to happen")
    name, input = call.get("tool_name"), call.get("tool_input")
    if not isinstance(name, str) or not isinstance(input, dict):
        raise Problem("the call names no tool, or no input")
    if not workspace:
        raise Problem("CLAUDE_PROJECT_DIR does not say where the workspace is")
    if name not in CLAUDE:
        found = Decision("refuse", None, "the rules cannot name this tool yet")
    else:
        tool, field = CLAUDE[name]
        what = input.get(field)
        if tool != "shell" and isinstance(what, str) and what and not what.startswith("~"):
            what = str(Path(call["cwd"]) / what)  # the agent may have moved to another folder
        found = load_rules(rules).decide(tool, what, workspace)
    if found.decision == "refuse":
        print(f"Circulus refuses {plain(name)}: {plain(found.why)}.", file=sys.stderr)
        return 2
    if found.decision == "ask":
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "ask",
            "permissionDecisionReason": f"Circulus: {plain(found.why)}."}}))
    # When it is allowed, say nothing: "allow" would skip the permissions of Claude Code itself.
    return 0


# --- The command line -------------------------------------------------------


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Decide about an action before it happens.")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("check", help="say whether the rules can be used")
    two = commands.add_parser("decide", help="judge one action")
    three = commands.add_parser("hook", help="judge the call that Claude Code gives on stdin")
    four = commands.add_parser("settings", help="print the hook settings for Claude Code")
    for command in [one, two, three, four]:
        command.add_argument("rules")
    two.add_argument("tool", choices=TOOLS)
    two.add_argument("what", help="a path, or a whole command")
    two.add_argument("--workspace", default=".", help="where paths start (default: here)")
    two.add_argument("--work", help="the id that the loop gave this piece of work")
    two.add_argument("--json", action="store_true", help="print one JSON object")
    try:
        options = parser.parse_args(arguments)
    except SystemExit as stop:
        return stop.code

    if options.command == "hook":
        try:
            return hook(options.rules, sys.stdin.read(), os.environ.get("CLAUDE_PROJECT_DIR"))
        except BaseException as error:
            print(f"Circulus refuses this: {plain(error) or type(error).__name__}", file=sys.stderr)
            return 2

    gate = found = problem = None
    try:
        gate = load_rules(options.rules)
        if options.command == "decide":
            found = gate.decide(options.tool, options.what, options.workspace)
    except (Problem, OSError, RuntimeError) as error:
        problem = plain(error)
    if options.command == "decide" and options.json:
        print(json.dumps({
            "format": RESULT_FORMAT, "result": "problem" if problem else found.decision,
            "work": options.work, "tool": options.tool, "what": options.what,
            "rule": found.rule if found else None, "why": problem or found.why,
            "revision": gate.revision if gate else None}, ensure_ascii=False))
    elif problem:
        print(f"Problem: {problem}", file=sys.stderr)
    elif options.command == "decide":
        print(f"{found.decision}  {options.tool} {plain(options.what)}: {plain(found.why)}")
    elif options.command == "settings":
        print(json.dumps({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
            {"type": "command", "command": hook_command(options.rules), "timeout": 30}]}]}}, indent=2))
    else:
        print(f"The rules can be used: {', '.join(gate.rules)}. What they do not name is refused.")
    if problem:
        return 2
    return 0 if not found or found.decision == "allow" else 1


if __name__ == "__main__":
    sys.exit(main())
