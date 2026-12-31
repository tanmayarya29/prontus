# Adding a language

Prontus runs everyday commands without a model in English, Hindi and Hinglish. Other typed languages go to your model. This page is
how to make one more language work without it.

## Typed and spoken are two jobs

- **Typed** commands need code in this repository only. Start here.
- **Spoken** commands also need a speech model that hears the language. The multilingual model used now covers Hindi and no other
  Indian language. `language` in the settings accepts `english`, `hindi` or `both`. A new spoken language means a model for it and
  changes in [`voice.py`](../src/prontus/voice.py) and [`config.py`](../src/prontus/config.py). Please open an issue before you start.

## How typed Hindi works

[`Engine.understand()`](../src/prontus/engine.py) calls `to_english()` in [`hindi.py`](../src/prontus/hindi.py). It turns
"notes kholo" into "open Notes", which the rest of Prontus already understands. When it is not certain it returns `None`, and the
request goes on as it was said. A new language is a new module with the same job, called from the same place.

In `hindi.py`:

| Name | What it holds |
|---|---|
| `WORDS` | The native script spelled in English letters |
| `SPELL` | Common ways to type the same word |
| `FILLER` | Words that change nothing, like "please" |
| `FIXED` | Whole commands with a set meaning |
| `SHAPED` | Commands with a name or text inside, like "open X" |

## Steps

1. Ask people who speak the language how they would say ten everyday requests. Use their words, not a translation.
2. Add them to [`exam.py`](../src/prontus/exam.py) as a new group, and run `uv run prontus test --quick` to see them fail.
3. **Teach it "don't" first.** `negated()` and `refused()` in `hindi.py` stop "don't delete it" from acting, and
   [`safety.py`](../src/prontus/safety.py) relies on `negated()`. Add your language's words for no and don't, with a test that
   shows the command doing nothing.
4. Add the patterns until your group passes. If a pattern could mean two things, leave it out. A slow right answer beats a fast
   wrong click.
5. Run `uv run --extra dev ruff check .` and `uv run --extra dev --with numpy pytest -q`. Both work on Linux, so you don't need a
   Mac to start. Try it on an Apple Silicon Mac, or ask someone who has one, before you call it done.

Replies stay in English until you add them next to the `is_hindi()` branches.
