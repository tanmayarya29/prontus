# Roadmap

Each stage has a gate. Do not start the next one before it passes.

## 0.1 Works on one Mac (now)
Done: instant commands in three languages, memory and lessons, app knowledge, automatic model switching, main window, small icon and
wide bar, offline voice with whispers, Mac app, phone remote, MCP server, a wide test (`prontus test`), tests on a pretend Mac.
**Gate:** 20 everyday tasks run on a real Mac, three times each. At least 18 succeed, none does harm.

## 0.2 Trustworthy and measured
- A public task set with a runner that records success, first action and total time, for Prontus, Skydive and one other project
  on the same Mac.
- Compare local planners on those tasks and pick the default from the results.
- A developer-signed app, so updates keep their permissions and other people can download it.
- Drag and drop, and hovering.
- Knowing the owner's voice from others. Today it goes by what is said, not by who says it.
- Watching the screen as video, as Skydive does. Too heavy for a 16 GB Mac today; pictures of one window are used instead.
**Gate:** plain commands start in under 150 ms on a real Mac (median), and the task set passes 85%.

## Windows and Linux
First version and a native Windows app with an installer done. Next: code signing, a run on real PCs, calendar, text in pictures, screen sharing, and terminal commands on Windows.

## Phones
Done in 0.1: use the Mac from Android or iPhone (`prontus phone`).

**Android, controlling the phone itself: possible, outside the Play Store.** An accessibility service can read the screen and tap
in other apps, so the same reflex, recall, planner and safety design carries over, with a small on-device model or the Mac doing
the thinking. Google Play
[prohibits](https://support.google.com/googleplay/android-developer/answer/10964491) apps that use that service to plan and act on
their own, so it would be installed directly as an APK. First version: a Kotlin backend with the same six methods, plain commands
only, on a spare phone. Never in banking or payment apps.

Read in January 2027, and worth checking again before starting:
- Phones with Google's services are beginning to block apps from developers who have not verified their identity: in Brazil,
  Indonesia, Singapore and Thailand already, and elsewhere during 2027. Registering, or installing with ADB or the "advanced
  flow", gets past it
  ([report](https://www.heise.de/en/news/Starting-January-2027-Google-expands-Android-developer-verification-worldwide-11534186.html)).
- Phones with Advanced Protection on block accessibility services in apps that are not accessibility tools. Prontus must not
  claim to be one ([report](https://www.heise.de/en/news/Android-17-Google-cracks-down-on-Accessibility-API-abuse-11210703.html)).
- A directly installed app needs "Allow restricted settings" before its accessibility service can be switched on
  ([Google's help](https://support.google.com/android/answer/12623953)).

**iPhone, controlling the phone itself: not possible for any app outside Apple's own.** iOS keeps apps apart. What can be built is
Siri and Shortcuts actions that send a request to the Mac, and actions in the few apps that offer them.

## 0.3 Other people can use it
- Native Swift helper for input, screen reading and the bar. Python keeps the planning.
- Notarised download, updates, onboarding, crash reports that are off by default.
- Undo for file actions, and saved routines you can edit.
**Gate:** ten strangers install it without help.

## 1.0 Open source, properly
- Windows (UI Automation) and Linux (AT-SPI) backends behind the same six methods.
- Plugin interface for commands and planners. Stable protocol. Outside security review.

## Enterprise
Companies will ask what it did, who allowed it and how to turn it off, before they ask how fast it is.
- Managed policy file: allowed apps, sites, planners and tiers, set by IT and not changeable by the user.
- Audit log sent to the company's own system, with redaction rules.
- Company model endpoints (Bedrock, Vertex, self-hosted vLLM), single sign-on, role-based policy.
- MDM deployment with permissions set in advance.
- A control server only for policy and audit. Screens and actions stay on each machine, so there is little to scale.

## Not planned
A general chat assistant, cloud-hosted desktops, or anything that hides from the sites and apps it works in.
