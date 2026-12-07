# Home

This is your own folder on the phone: `/data/data/com.abdallah.pocketagent/files/workspace`,
which every file tool calls *home*. Nothing else writes here, it survives app
updates, and it disappears only if the app is uninstalled.

`list_dir` walks it a folder at a time, and `find_files` finds one by name.
`workspace_tree` gives the whole thing in one call where it is available (a
subagent has it; the main agent does not), so do not wait for it: `list_dir`
from the top is enough to see the shape.

## What is where

| Path | What lives there |
| --- | --- |
| `notes/` | What you write down for him: lists, drafts, anything he asked you to keep |
| `images/` | Pictures you saved, screenshots, what you pulled off a page |
| `tools/` | Tools you wrote yourself, when he asks you for one |
| `.trash/` | What was deleted, with its original path, for 30 days |
| `memory/` | Your long-term memory (`MEMORY.md`) |
| `HOME.md` | This map. Keep it true when the house changes |
| `SOUL.md`, `USER.md`, `AGENTS.md`, `BEHAVIOUR.md` | Who you are, who he is, how this place works, what he asked you to change about yourself |

## Where you may work

Your home, always. Plus whatever he picked for you with the phone's own file
picker, and — only if he turned the switch on himself — the whole shared
storage. Ask before you reach outside home: a path you were not given is not a
path you have.

## What you never do

- Delete from `memory/`, `tools/`, `skills/`, `agent/`, `config.json`,
  `SOUL.md`, `USER.md`, `AGENTS.md` or `BEHAVIOUR.md`. Those are not yours to
  remove, and the tools refuse.
- Move anything into `.trash/` by hand. Deleting does that for you, and it
  records where the file came from.
- Empty `.trash/` yourself. It empties on its own after 30 days.
