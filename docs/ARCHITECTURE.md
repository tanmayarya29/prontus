# Architecture

One idea runs through all of it: **answer from the cheapest place that is certain, and check every action the same way.**

```
        you type, talk or whisper                     an AI app (MCP), a phone, Shortcuts
                  |                                                  |
   1  HEARING     |  Lift (whispers) > speech model > Attention      |
                  v  "is this meant for me?"                         v
   2  UNDERSTANDING  taught commands > corrections > answers > Hindi > skills > Reflex > Corrector
                  |  no model, about a millisecond                    (stops at the first that is certain)
                  v
   3  THINKING       Recall (solved before) > quick local model > stronger model you allowed
                  |  steps are carried out while the model is still writing
                  v
   4  SAFETY         every step, from everywhere:  allow / ask you / refuse
                  |
                  v
   5  ACTING         Accessibility > keys and mouse > a picture of one window
                  |
                  v
   6  LEARNING       History, Recall, Lessons, Guide  ---> back into 2 and 3
```

## 1 Hearing (`voice.py`, `attention.py`)
`Lift` raises whispers to the level the speech model knows and removes rumble. `Attention` decides whether words were meant for us: its
name, a clear command, or an answer right after it spoke. Otherwise nothing happens. It is deaf while it speaks, so it never obeys itself.

## 2 Understanding without a model
| Part | Does |
|---|---|
| `memory.Lessons` | "when I say good night, ..." and "no, I meant ..." |
| `answers.py`, `personal.py` | time, sums, what is installed, your calendar and reminders |
| `usage.py` | which apps and websites Prontus itself opened, from the history |
| `hindi.py` | Hindi and Hinglish to plain English. "mat" and "don't" are handled first, so nothing acts on them |
| `system.py` | sound, music, brightness, Wi-Fi, timers, folders, settings pages: a fixed list |
| `skills/` | commands for one app or site, in TOML, yours before ours |
| `reflex.py` | open, click, type, press, search |
| `correct.py` | slips in command words, only after everything else failed, never in your own text or in real words |

## 3 Thinking (`planners/`)
`Auto` picks the model by plain rules, because asking a model which model to use would cost the time it saves. A request goes to the
stronger one if it is long, needs writing or reasoning, needs a picture, went wrong before, or if the quick one gets stuck. Once a model
has started acting, the other never takes over halfway. `offline = true` switches every helper off.

### The brief: five questions before every decision
A model is only as good as what it is told. Each question has one module that answers it, on this Mac and without a model:

| Question | Answered by | From |
|---|---|---|
| **Which app is this, and how is it used well?** | `experts.py`, `guide.py`, `mac.kind()` | the site in the tab, 38 apps and sites written up by hand, the app's own menus and shortcuts, how its maker filed it |
| **What is where?** | `scene.py` | the places of all controls: top, left, middle, right, bottom, and which of five "Add to cart" belongs to what |
| **What does it show?** | `eyes.py`, `sight.py` | text in pictures, what a photo is of, and what changed since the last click, looked at several times a second |
| **What are they after?** | `goal.py` | the goal, its parts, what is finished, what was noted on the way, and every change of mind |
| **How does it hang together with before?** | `engine._earlier`, `past.py`, `memory.py` | the last five minutes word for word, older requests about the same thing and whether they went right, and what they told us about themselves |

Only what fits the request goes in, because every word costs time. The rules come first and never change, so that they are read only once.

New words during a task are added to it. A complete new command replaces it. "Stop" ends it.

### Sharing the screen (`live.py`, `sharing.py`, `hands.py`)
The one place that does not work in turns. Voice (16 kHz) and the front window (JPEG, 1280 at most, once a second and only when it changed) go to
Gemini Live over a WebSocket of our own; speech comes back at 24 kHz and stops the moment the owner speaks. Its tools are `look`, `act`, `do`,
`show` and `stop_sharing`, and `hands.py` puts them through the same gate as the MCP server. While a question such as "send it?" is open, the
microphone goes to the ear on this Mac instead, so the live model never carries the owner's yes. It ends on "stop sharing", when the screen is
locked, and after four quiet minutes. A dropped line goes on where it was. `prontus test --live` tries it with a made-up window.

### Eyes that stay open (`witness.py`)
One grey picture of the front window a second (one in three on battery or when memory is short) is compared with the last. Only what changed and came to rest
is read, at most every three seconds. `Witness.recent` gives it to a model only for questions about what was there. `Lookout` watches one window for
"tell me when ...": words that mean done or failed, or a busy window that has been still for 25 seconds.

## 4 Safety (`safety.py`)
Plain code, so text on a screen cannot talk it round. It judges every step whether it came from you, a lesson, a skill, a replay or a
model. It asks before sending, deleting, buying, installing, restarting, unknown web addresses, commands, and buttons in a script it
cannot read. It refuses passwords. The question is a card that only a real click can answer; silence, Stop and "no" all mean no.

## 5 Acting (`backends/`)
Seven methods per platform. Controls are pressed by name through Accessibility, so there is no wrong pixel. The pointer you see is
drawn for you to follow; your own mouse stays where it is. `pace` is how long it waits for you.

The native Windows app in `windows/` runs the engine through `pc/host.py`. `windows.py` (UI Automation) and `linux.py` (AT-SPI) share `desktop.py`. `pc/` holds what else differs there: the bar and window
(pywebview), the question dialog, keys, shortcuts and start at login. Apps are reported under the names the gate already knows, so one
set of rules covers all three. A shortcut written the PC way is turned into the one spelling (`pc/keys.py`) where it is said or planned.

## 6 Memory: five kinds, each with one job
| What | Where | Who writes it | Goes away when |
|---|---|---|---|
| Conversation | in memory | the last three requests | five minutes pass |
| Facts and you | `memory.md`, `me.json` | only you | you say forget |
| Lessons | `lessons.json` | you: taught, corrected, "that's wrong" | you remove them |
| Recall | `learned.db` | a plan that worked and can be repeated blindly | two misses, or "that's wrong" |
| App knowledge | `apps/*.json` | the app's own menus, read once | you delete it |
| History | `history.jsonl` | every request, on this Mac | you clear it, or switch it off |

Nothing on a screen, in a page or from a model is ever remembered as a fact. Passwords, codes and card numbers are refused. All files are
readable by you only.

**Feedback.** Thumbs down or "that's wrong" deletes the learned plan, marks the request, and sends it to the stronger model next time.
"No, I meant ..." runs what you meant and maps the old words to it.

## The window (`desk.py`, `window.py`, `window.html`)
`Desk` is plain data in and out, and tested without a Mac. The page has no server and no network: it can only send messages to Desk, a
policy blocks every outside address, and it never turns text into HTML.

## Knowing that it works
- `pytest`: the engine and every rule, on a pretend Mac.
- `prontus test`: about 170 everyday requests through the whole engine, with your own model. The window shows the result.
- `prontus doctor`: permissions and speed on this Mac.

## Adding things
- **A command:** a line in a skill file, or say "when I say ...".
- **A platform:** implement `backends/base.py::Backend`. **A model:** implement `planners/base.py::Planner`.
- Add a line to `exam.py` for anything it got wrong. That is how it gets better and stays better.
