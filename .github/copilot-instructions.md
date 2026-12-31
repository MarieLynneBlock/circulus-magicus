# Circulus Magicus

The full instructions are in [AGENTS.md](../AGENTS.md). Read that file before
you start, unless it is already in your context. It lists which file in
[instructions/](instructions/) to read for each task.

The critical rules, for tools that cannot open it:

- This book has its own git repository and GitHub remote. Commit and push from this
  folder only, and never add it to the parent `bibliotheca` repository.
- Everything that goes wrong is a refusal. A change to that needs a test that tries to get
  past it.
- The hook never answers "allow", and its command always ends with `|| exit 2`.
- A command of the shell is compared as a whole, without patterns.
- Never change a case in `tests/cases.json` to make a test pass.
- Never call Circulus a sandbox.
- Do not open `~/.bibliotheca` unless asked.
- Do not run `git init`, commit or push unless asked. No AI attribution in commits
  or pull requests.
- Check: `uv run -m unittest discover tests`
