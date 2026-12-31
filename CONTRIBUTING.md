# Contributing

**The easiest useful thing:** tell us one request it got wrong. Open an issue with the exact words. Each becomes a line in
[`exam.py`](src/prontus/exam.py) and stays fixed.

## Set up

```sh
git clone https://github.com/tanmayarya29/prontus && cd prontus
uv run --extra dev --with numpy pytest -q   # works on Linux too: the tests use a pretend Mac
uv run prontus test --quick                 # everyday requests that need no model
```

## Good first changes
Start with the [good first issues](https://github.com/tanmayarya29/prontus/labels/good%20first%20issue). Questions and ideas go in
[Discussions](https://github.com/tanmayarya29/prontus/discussions).

- **A skill** for an app you use: a small TOML file, see [`skills/`](src/prontus/skills). No Python needed.
- **Your language.** [Adding a language](docs/ADD_A_LANGUAGE.md) walks through it, using Hindi as the example.
- **A guide line** for an app in [`guide.py`](src/prontus/guide.py).

## How changes get in
1. Add the request to `exam.py`, or write a test, and see it fail.
2. Fix it. Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for where things belong.
3. Open a pull request. An agent may comment on it. A person decides.

A rule that acts without a model must be certain. When unsure, let the model have it: a slow right answer beats a fast wrong click.
Changes to `safety.py`, `shell.py`, `confirm.py` or `Engine._gate` need a test that shows the attack failing.

You can use AI tools. You answer for what you send, so run it and read it first.
