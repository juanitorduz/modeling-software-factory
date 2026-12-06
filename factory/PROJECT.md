# Project notes for the factory

Every factory agent reads this file after `AGENTS.md` or `CLAUDE.md`. The
install fills in each section. Keep it short: an agent reads all of it on every
step.

## What this project is for

Two or three sentences: what the package or site does, who uses it, and what a
good change looks like here.

## Setting up a fresh worktree

The commands that make a new worktree ready to run tests, in order. For
example, `uv sync --all-extras`.

How to commit so the repo's git hooks find their tools. For example,
`uv run git commit -m "<message>"` when the hooks need the project environment.

## Commands

- Lint the changed files: `<command>`
- Run one test file: `<test command> <path to the test file>`
- Build the docs or run one notebook, when the project has them: `<command>`

## Modeling hot spots

The places where a small change gives wrong numbers: parameterizations this
project uses, shape and dim conventions, scaling done at fit and at predict,
seeds, and the slow tests to leave out of a test scope.

The diagnostics that count for this project's models, and the value of each
that is good enough. The modeling reviewer holds every branch to this list.
Name the checks of the project's own paradigm here: the factory's prompts name
none.
