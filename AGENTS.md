# Circulus Magicus

Read [README.md](README.md) first, then [circulus.py](circulus.py). The code is one file:
the time limit, the rules, the lock, deciding, the adapter for Claude Code, the command line.

## Always

- Everything that goes wrong is a refusal: a crash, a time-out, a field that is not known, a
  rule that cannot be read. A change to that needs a test that tries to get past it.
- In Claude Code only exit code 2 refuses. Any other failure lets the action through, so the
  hook command always ends with `|| exit 2`.
- The hook never answers "allow". That would skip the permissions that the user set in the
  tool itself. Circulus can only make them narrower.
- A command is compared as a whole. Do not add patterns for commands, and do not try to read
  what a command would do: there is always another way to write it.
- The lock covers the rules, this folder and the hook settings. A new place where a tool reads
  its hooks goes into `SETTINGS`, with a test.
- The form of the rules and their meaning come from the gate of Homunculus. `tests/cases.json`
  says what both must decide: never change a case to make a test pass. Catena keeps a copy of
  that file: after a change, copy it there and run its check.
- A new tool of Claude Code is refused until somebody maps it. Look up its fields in the
  current documentation, and do not rely on memory.
- After a change to the hook, also run `uv run python tests/with_claude_code.py`. It uses the
  real Claude Code with a script in place of the model. Never turn it into a run with a model.
- Never call Circulus a sandbox, or an agent safe. It judges one call at a time.
- A change to the fields of the JSON result needs a new `format` name.
- Exit codes: 0 when allowed, 1 when refused or when a person must answer, 2 for a problem.
  The hook has its own, because Claude Code decides what they mean: 0 or 2.
- `example/rules.yaml` is made by hand.
- Do not open or quote `~/.bibliotheca` unless asked, and never copy anything from it into
  this repository.
- A test never uses the real home folders, a key or the network.
- Do not invent results. Never present an example made by hand as a real run.
- Keep it one code file that can be read in one sitting, and PyYAML is the only
  dependency: add no other without asking.
- Out of scope unless asked: an adapter for Copilot, web and MCP tools, comparing files after a
  run, reading what a command does, a log.
- Only the adapter knows Claude Code. The rules and the decisions depend on no tool, and this
  book itself needs no hooks, slash commands or settings of one.
- Use British spelling in prose. Plain names in the code: the Latin belongs in the README.
- This book has its own git repository and GitHub remote. Commit and push from this
  folder only, and never add it to the parent `bibliotheca` repository.
- Do not run `git init`, commit or push unless asked.
- Check: `uv run -m unittest discover tests`

## Before you

Read the file for the task first. Not every tool loads these by itself.

| Before you | Read |
|---|---|
| Commit | [commits.instructions.md](.github/instructions/commits.instructions.md) |
| Create a branch | [branches.instructions.md](.github/instructions/branches.instructions.md) |
| Open or edit a pull request | [pull-requests.instructions.md](.github/instructions/pull-requests.instructions.md) |

The paths start at this book's root, the folder that holds `circulus.py`.

## About these files

Edit this file first. `.claude/CLAUDE.md` is a symlink to it, for Claude Code.
`.github/copilot-instructions.md` points here and repeats the critical rules, for
Copilot tools that do not read `AGENTS.md`. Rules for one topic go in
`.github/instructions/`, with a row in the table above.
