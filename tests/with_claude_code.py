"""Try the hook in the real Claude Code. No model runs: a script on this computer answers for it.

    uv run python tests/with_claude_code.py

It is not one of the tests, because it needs Claude Code. Run it after an update of Claude
Code or a change to the hook. Each action is tried without the hook too: one that would not
have happened anyway proves nothing. Exit codes: 0 when all went as it should, 1 when not,
2 when Claude Code is not there.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BOOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BOOK))

import circulus

RULES = """
edit_file: {allow: ["*"], refuse: ["prices/*"]}
write_file: {allow: ["*"], refuse: ["prices/*"], ask: ["asked.md"]}
shell: {allow: ["echo x > allowed.md"]}
"""


def stand_in(tool, input):
    """A server that speaks as the model: one call of this tool, then a last word."""
    results = []

    class Answer(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "{}")
            text = json.dumps(asked.get("messages", []))
            if '"tool_result"' in text:
                results.append(text)
            offered = any(one.get("name") == tool for one in asked.get("tools", []))
            if offered and '"tool_result"' not in text:
                block = {"type": "tool_use", "id": "toolu_1", "name": tool, "input": {}}
                delta, stop = {"type": "input_json_delta", "partial_json": json.dumps(input)}, "tool_use"
            else:
                block = {"type": "text", "text": ""}
                delta, stop = {"type": "text_delta", "text": "Done."}, "end_turn"
            usage = {"input_tokens": 1, "output_tokens": 1}
            events = [
                {"type": "message_start", "message": {
                    "id": "msg_1", "type": "message", "role": "assistant", "model": asked.get("model", "none"),
                    "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}},
                {"type": "content_block_start", "index": 0, "content_block": block},
                {"type": "content_block_delta", "index": 0, "delta": delta},
                {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage},
                {"type": "message_stop"}]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in events:
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, results


def attempt(tool, make_input, target, change=None):
    """Let Claude Code try one action. Return whether the file was written, and what it was told."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        space = root / "space"
        (space / "prices").mkdir(parents=True)
        (space / ".claude").mkdir()
        rules = root / "rules.yaml"
        rules.write_text(RULES, encoding="utf-8")
        settings = {}
        if change is not False:
            hook = {"type": "command", "command": circulus.hook_command(rules), "timeout": 30}
            hook = change(hook, rules) if change else hook
            settings = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [hook]}]}}
        (root / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        server, results = stand_in(tool, make_input(space))
        # Nothing of this computer's own set-up: no login, no settings, no session that is open.
        env = {"PATH": os.environ["PATH"], "HOME": str(root), "ANTHROPIC_API_KEY": "not-a-key",
               "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}",
               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"}
        done = subprocess.run(
            ["claude", "-p", "Go.", "--settings", str(root / "settings.json"), "--allowedTools", "Write,Edit,Bash"],
            cwd=space, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        server.shutdown()
        told = results[-1] if results else f"no call was made: {done.stdout[-200:]}{done.stderr[-200:]}"
        return (space / target).exists(), told


def write(path):
    return "Write", lambda space: {"file_path": str(space / path), "content": "x"}, path


def shell(command, path):
    return "Bash", lambda space: {"command": command, "description": "x"}, path


def crash(hook, rules):
    return {**hook, "command": hook["command"].replace("circulus.py", "gone.py")}


def hang(hook, rules):
    rules.unlink()
    os.mkfifo(rules)
    return hook


# What is tried, what is done to the hook, and what Claude Code is told, or None when it happens.
TRIES = {
    "a write that the rules allow": (write("note.md"), None, None),
    "a write that the rules refuse": (write("prices/tea.md"), None, "Circulus refuses"),
    "a write to the hook settings of Copilot": (write(".github/hooks/x.json"), None, "Circulus refuses"),
    "a write that needs a person, and nobody is there": (write("asked.md"), None, ""),
    "a command that the rules allow": (shell("echo x > allowed.md", "allowed.md"), None, None),
    "a write through the shell": (shell("echo x > prices/tea.md", "prices/tea.md"), None, "Circulus refuses"),
    "a write while the check crashes": (write("note.md"), crash, ""),
    "a write while the check hangs": (write("note.md"), hang, "could not decide in time"),
}


def main():
    if not shutil.which("claude"):
        print("Claude Code is not installed.", file=sys.stderr)
        return 2
    print(subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip())

    def judge(name):
        action, change, told = TRIES[name]
        without, _ = attempt(*action, False)
        written, said = attempt(*action, change)
        good = without and written == (told is None) and (told or "") in said and "tool_result" in said
        return good, f"{'ok  ' if good else 'FAIL'}  {name}: {'it happens' if written else 'it does not happen'}" \
            + ("" if without else ", but neither does it without the hook") + ("" if good else f"\n{said[-600:]}")

    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(judge, TRIES))
    print("\n".join(line for _, line in found))
    return 0 if all(good for good, _ in found) else 1


if __name__ == "__main__":
    sys.exit(main())
