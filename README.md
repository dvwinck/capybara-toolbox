<p align="center">
  <img src="assets/banner.svg" alt="Capybara Toolbox: calm, capable skills and plugins for Claude Code" width="100%">
</p>

<p align="center">
  <a href="https://github.com/dvwinck/capybara-toolbox/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/dvwinck/capybara-toolbox/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-6E9E5B.svg"></a>
  <img alt="Python: standard library only" src="https://img.shields.io/badge/python-stdlib%20only-C8553D.svg">
  <a href="README.pt-BR.md"><img alt="Leia em português" src="https://img.shields.io/badge/leia-portugu%C3%AAs-E8A33D.svg"></a>
</p>

# Capybara Toolbox

A small, carefully built collection of skills and plugins for [Claude Code](https://claude.com/claude-code). Every plugin is self-contained, dependency-free where it can be, tested, and installable with two commands from the plugin marketplace.

## What's inside

| Plugin | What it does | Changes |
| --- | --- | --- |
| [**ar-board**](plugins/ar-board) | A local approve/reject board. The agent proposes N options, you judge them one by one with the keyboard (`A` approve, `R` reject, `M` maybe) and leave comments; the agent then acts only on what you approved and remembers your preferences for the next rounds. Boards can use their own wording and colours for the three choices (for example Delete / Keep / Later) and ask for a second press on risky cards. It also ships question-board, a form for a round of independent questions. | [CHANGELOG](plugins/ar-board/CHANGELOG.md) |
| [**publish-check**](plugins/publish-check) | A read-only scan of a git repository, working tree and full history, for Claude conversation links, home paths, e-mail addresses and your own internal names, to run right before something goes public. Not a secret scanner. | [CHANGELOG](plugins/publish-check/CHANGELOG.md) |
| [**tidy-board**](plugins/tidy-board) | Stale git branches, worktrees and stashes as cards on a local board. Each card shows its proof of being merged; you choose delete, keep or later; a separate `apply` re-checks every approved item before deleting it, and anything that exists in one place only is backed up first. | [CHANGELOG](plugins/tidy-board/CHANGELOG.md) |
| [**housekeeping**](plugins/housekeeping) | Small tools that keep a repository and a work session honest without editing your tracked files. doc-truth checks that what your markdown documents say exists (cited paths, links and anchors, EN/PT-BR heading parity, versions and plugin lists against the manifests); handoff writes an end-of-session note whose git facts come from git and whose citations are verified, and names the session after it; todo-sweep triages TODO and FIXME comments, oldest first, on a local board; tweet sums up the current session in 280 characters, always written by Haiku. | [CHANGELOG](plugins/housekeeping/CHANGELOG.md) |
| [**header-footer**](plugins/header-footer) | A header line at the top of every Claude reply (time, date, branch and more), computed by a hook so it is never guessed, and a configurable status-line footer (session tokens, plan limits, clock, branch, model, context). One config file, one command to turn each piece on or off or to pick its fields. | [CHANGELOG](plugins/header-footer/CHANGELOG.md) |
| [**tab-keeper**](plugins/tab-keeper) | Your iTerm2 windows, tabs and panes saved with the Claude session running in each one, and reopened later with every session resumed in its own pane. After a crash or a restart it reopens the Claude sessions whose pane is gone, from a registry its hooks keep. Nothing opens before you see the plan. macOS and iTerm2 only. | [CHANGELOG](plugins/tab-keeper/CHANGELOG.md) |
| [**session-finder**](plugins/session-finder) | A two-panel terminal browser in the spirit of Midnight Commander that finds any Claude Code session by words from its conversation and an approximate date, shows its metadata, lets you read it and resumes it with `claude --resume`. Claude can run the same search and answer with the resume command. The index stays local, in your Claude config directory. | [CHANGELOG](plugins/session-finder/CHANGELOG.md) |

## Install

Inside Claude Code:

```text
/plugin marketplace add dvwinck/capybara-toolbox
/plugin install ar-board@capybara-toolbox
/plugin install publish-check@capybara-toolbox
/plugin install tidy-board@capybara-toolbox
/plugin install housekeeping@capybara-toolbox
/plugin install header-footer@capybara-toolbox
/plugin install tab-keeper@capybara-toolbox
/plugin install session-finder@capybara-toolbox
```

Install only the plugins you want, restart Claude Code, then ask in plain language or call the skill by name:

| Plugin | Ask Claude | Or call |
| --- | --- | --- |
| ar-board | *"give me 10 improvements for this repo as an AR board"* | `/ar-board:ar-board`, `/ar-board:question-board` |
| publish-check | *"scan this repo for leaks before I publish it"* | `/publish-check:publish-check` |
| tidy-board | *"clean up my stale branches"* | `/tidy-board:tidy-board` |
| housekeeping | *"check the docs"*, *"write a handoff"*, *"triage the TODOs"*, *"summarize this session in a tweet"* | `/housekeeping:doc-truth`, `/housekeeping:handoff`, `/housekeeping:todo-sweep`, `/housekeeping:tweet` |
| header-footer | *"put the branch in the header"*, *"turn the footer on"* | `/header-footer:header-footer` |
| tab-keeper | *"save my tabs"*, *"iTerm crashed, reopen my sessions"* | `/tab-keeper:tab-keeper` |
| session-finder | *"find the session where we discussed X"*, *"install the session browser"* | `/session-finder:session-finder`; the browser: `session-finder` in a terminal |

<details>
<summary>Other ways to install</summary>

**From a local clone** (no GitHub access needed):

```bash
git clone https://github.com/dvwinck/capybara-toolbox.git
```

```text
/plugin marketplace add ./capybara-toolbox
/plugin install ar-board@capybara-toolbox
```

**Without the plugin system** — copy a plugin's skills into `~/.claude/skills`:

```bash
./install.sh --list            # available plugins
./install.sh ar-board          # install or upgrade
./install.sh ar-board --uninstall
```

**Single-file variant** — [`plugins/ar-board/dist/ar-board-single-file.SKILL.md`](plugins/ar-board/dist/ar-board-single-file.SKILL.md) is a self-contained `SKILL.md` with the server script embedded (it installs the script into `~/.claude/ar-board/` on first use), for surfaces that accept a lone `SKILL.md`. The plugin install above is the supported route.

> **Pick one route.** Installing through the marketplace *and* with `install.sh` leaves two copies of the same skill (`/ar-board:ar-board` and `/ar-board`). Uninstall one of them (`claude plugin uninstall ar-board@capybara-toolbox` or `./install.sh ar-board --uninstall`).

</details>

## Repository layout

```text
.
├── .claude-plugin/marketplace.json   # the catalog (name: capybara-toolbox)
├── plugins/
│   ├── ar-board/                     # each plugin is self-contained
│   ├── publish-check/
│   ├── housekeeping/
│   ├── header-footer/                # also ships a hook (hooks/hooks.json)
│   ├── tab-keeper/                   # hooks too; talks to iTerm2 through osascript
│   ├── session-finder/               # a curses browser and a SQLite FTS5 index
│   └── tidy-board/                   # vendors a generated copy of the ar-board engine
│       ├── .claude-plugin/plugin.json
│       ├── skills/tidy-board/        # SKILL.md, scripts/, examples/
│       ├── tests/  tools/
│       └── CHANGELOG.md
├── tools/marketplace.py              # keeps the catalog in sync with the plugins
├── tests/                            # catalog tests
├── assets/                           # logo and banner (SVG)
└── install.sh                        # manual installer
```

## Contributing

Issues and pull requests are welcome; start with [CONTRIBUTING.md](CONTRIBUTING.md). Security reports: [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) © 2026 Diogo Winck
