# ![Circulus Magicus. Stay inside.](.github/assets/banner.svg)

*Circulus magicus*, "the magic circle": whoever drew it could work with a demon, as long as
the demon could not cross the line. Stay *inside*.

An instruction such as "do not touch the prices" is a request. Circulus makes a lock of it. It
looks at each action of an agent before it happens and allows it, refuses it, or asks you. The
rules are in one file that does not depend on the tool.

It has one adapter, for Claude Code. The rules have the form of the gate in
[Homunculus](https://github.com/MarieLynneBlock/homunculus), which still uses its own code.
No model is involved.

## Run it

You need [uv](https://docs.astral.sh/uv/) and macOS or Linux. There is no key and no cost.

```sh
uv run circulus.py check example/rules.yaml
uv run circulus.py decide example/rules.yaml edit_file prices/tea.md --workspace /tmp
```

The second one says `refuse`, because the rules say so. Nothing is touched. Paths start in the
workspace, which is the current folder without `--workspace`. Here that would be the folder of
Circulus itself, where the lock refuses every change.

| Exit code | Meaning |
|---|---|
| 0 | Allowed, or for `check`: the rules can be used |
| 1 | Refused, or a person must answer |
| 2 | A problem: there is no decision, so do not do it |

With `--json`, `decide` prints one object: `format` (`circulus-result-1`), `result` (`allow`,
`refuse`, `ask` or `problem`), `work` (the id of the piece of work, if `--work` gave one),
`tool`, `what`, `rule` (or `lock`, or `null` when no rule names it), `why` and `revision`, a
fingerprint of the rules.

The tests:

```sh
uv run -m unittest discover tests
```

## The rules

```yaml
read_file:
  allow: ["*"]
edit_file:
  refuse: ["prices/*"]
  ask: ["README.md"]
  allow: ["*.md"]
write_file:
  allow: ["notes/*"]
shell:
  allow: ["git status", "git diff"]
```

- `refuse` goes before `ask`, and `ask` before `allow`. What no rule names is refused.
- A path starts at the top of the workspace. `*` also covers the folders below.
- Circulus looks at where a path ends up, after `..` and links. Capitals and the way an accent
  is written make no difference. Outside the workspace, everything is refused.
- **A command is compared as a whole.** `git status` allows that and nothing else, so not
  `git status > prices/tea.md`. `*` can only stand alone, under `ask` or `refuse`. It then
  covers every command, also the ones under `allow`, because the strictest rule wins.
- Rules with a mistake in them refuse everything.

**The lock.** No rule can let an agent edit or write the rules themselves, the folder of
Circulus, or the files where Claude Code and Copilot keep their hooks.

Homunculus reads the same file, as long as it holds only `read_file` and `edit_file`: it
refuses rules for tools that it does not have.

## In Claude Code

```sh
uv sync
uv run circulus.py settings <your rules>
```

This prints the hook settings, with the paths of this computer. Put them in
`.claude/settings.json` of the project, or in a file for `claude --settings`. Circulus never
writes them itself.

| Claude Code | In the rules |
|---|---|
| `Read` | `read_file` |
| `Edit`, `NotebookEdit` | `edit_file` |
| `Write` | `write_file` |
| `Bash`, `PowerShell` | `shell` |
| Everything else, such as `Grep`, `WebFetch` and MCP | Refused, because the rules cannot name it yet |

- **Allowed** means that Circulus has no objection. The permissions of Claude Code still count.
- **Refused** goes back to the agent with the reason, and the session goes on.
- **Ask** shows you the question of Claude Code. When nobody can answer, it does not happen.

Claude Code lets an action through when a hook crashes or takes too long. So the command ends
with `|| exit 2`, which makes a refusal of every crash, and Circulus refuses by itself when it
has not decided within 5 seconds.

To try that in the real Claude Code, without a model:

```sh
uv run python tests/with_claude_code.py
```

A script on this computer answers in place of the model and asks for eight actions, also while
the check crashes and while it hangs. Tried with Claude Code 2.1.241.

## Copied code

Books do not import each other. Reading the rules, comparing names and deciding were adapted
from `homunculus.py` in Homunculus, at commit `2d02fd7`. `tests/cases.json` holds cases that
both gates must judge the same.
[Catena](https://github.com/MarieLynneBlock/catena-aurea) keeps a copy of it, takes the cases
through both, and fails when an answer or the copy differs.

## Limits

- **It is a lock on tool calls, not a sandbox.** An allowed command can do anything, also to the
  lock: `make test` runs whatever the Makefile says, and an agent that may edit the Makefile
  decides what that is.
- It judges one call at a time, by its tool and its path or command. It does not judge what is
  written, and it does not look at what changed afterwards.
- A link that is swapped between the decision and the action is not seen.
- The time limit starts when Python does. If the computer cannot even start it within the limit
  of Claude Code, the action goes through.
- Refusing every tool that is not in the table makes Claude Code a lot less handy: it cannot
  search with `Grep`, or start another agent.
- There is no adapter for Copilot. Copilot CLI reads the same settings, but its documentation
  does not name the fields inside a call. A field that Circulus does not know is refused.
- An agent that is started without the hook has no lock at all.
