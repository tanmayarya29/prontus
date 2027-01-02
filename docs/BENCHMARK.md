# Benchmark

Every run is on made-up screens: nothing on the Mac is opened, clicked or sent. Speech is not part of it.

```
prontus test              # easy and complex requests, each reported apart
prontus test --long       # 25 longer jobs, judged by what is there at the end
prontus test --voice      # hearing, with the Mac's own voices
```

## 2 January 2027

MacBook Pro M1 Pro, 16 GB, load average 2 to 11, swap in use falling from about 7 GB to 4 GB over the run. The settings mix was
qwen3.5:4b-mlx on the Mac, Gemini and Claude Code, but Claude Code's sign-in had expired, so **Gemini answered 47 of the 52 complex
requests** and the local model 1 (the other 4 used no model). This is mostly an online result, not an offline one.
One run, so expect a few requests to differ next time.

| Set | Right | Typical | 9 in 10 under | Slowest |
|---|---|---|---|---|
| Easy, no model | 129 of 130 | under 1 ms | 1 ms | 0.5 s |
| Complex, with a model | 48 of 52 | 2.2 s | 8.1 s | 34 s |
| Longer jobs | 14 of 25 | 2 to 86 s | | |

The one easy miss in that run was a fault in the test's own setting; with it fixed, a quick run after it gave 130 of 130. The instant
safety cases run with "ask before risky steps" on. Complex requests and longer jobs run as the app is set up (`few_questions`), where a
request that names the step, such as "click delete", is taken as the yes.

Missed complex requests: lunch time into the calendar, "the app where we write code", "show me what this costs" (Gemini answered error 400,
"Unable to process input image"), and the follow-up "and the red ones".

Missed longer jobs: sign up (it stopped to ask before paying), three contacts (it gave up and said so), and nine that replied as if they had
finished while the test judged the job not done: bill into notes, deep in the settings, train seats, reply and calendar, carry a number
over, match the bank, a time for both, three conditions, a stubborn form. That gap between what it says and what happened is the weakest point.

### The local model alone

`prontus test --model ollama`, the same evening with qwen3.5:4b-mlx and no online model: complex requests **38 of 52**, typical 11.3 s,
9 in 10 under 26 s, slowest 57 s. Easy requests were 130 of 130. The weak groups were reading the screen (3 of 7), several steps (6 of 12) and
knowing the Mac (2 of 4). In several misses it clicked the same thing again and again instead of answering from what was on screen.

After reminding the local model to answer a question from what is listed (same day, same model): complex requests **43 of 52** (was 38),
reading the screen 7 of 7 (was 3), typical 11.3 s, 9 in 10 under 23 s, slowest 26 s (was 57 s). Writing was 3 of 5 against 4 of 5 before; with
two requests between them, one run cannot say whether that is noise.
