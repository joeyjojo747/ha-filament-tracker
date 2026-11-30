# Kickoff prompt

Paste everything in the block below as your first message to Claude Code, started in this folder.

```
Build the Filament Tracker app in this folder.

Start by reading, in this order:
1. CLAUDE.md
2. docs/superpowers/specs/2026-11-30-filament-tracker-design.md (the approved design)
3. docs/superpowers/plans/2026-11-30-filament-tracker.md (the implementation plan)
4. docs/capturing-fixtures.md

The design is approved and the plan is written, so do not brainstorm or re-plan. Execute the plan task by task, in order, yourself in this session (use the superpowers:executing-plans skill if it is available). Test-driven for every task: write the failing tests, run them and show they fail, implement, run them and show they pass, then commit with the message the task gives.

Before writing any code:
- Run `git init` if this is not already a repository, and commit the docs as they are.
- Tell me in a few lines what you understand the app does and list the eight tasks, so I can see we agree.
- Then walk me through Task 1 Step 1. I need to capture entity data from my Home Assistant before you can write the parsers. Ask me whether I want to copy it by hand or have you fetch it with a token in .env, and help me with whichever I choose.

Stop and check with me at these points: the fixtures in Task 1, the MQTT broker check in Task 7, and the install and printer checklist in Task 8. Otherwise keep going from task to task without asking.

If something on my real system does not match the plan (an attribute name, a status value, an entity id), the real system wins. Fix the code and tests, note it in tests/fixtures/README.md, and tell me what changed. If something would change what the app does, rather than how it is built, stop and ask me first.

At the end of each task give me a short report: what was built, the test results, and anything you decided that the plan left open.
```

## Later prompts you may need

**Resuming in a new session**

```
Read CLAUDE.md and the plan in docs/superpowers/plans/. Check git log and the plan's checkboxes to see which tasks are done, run the full test suite, then carry on from the next unfinished task.
```

**After capturing the print-weight fixtures**

```
The print_weight fixtures in tests/fixtures/ are now real captures. Check the parser in app/bambu.py against them, fix it if the attribute names differ from what was assumed, update tests/fixtures/README.md, and run the full suite.
```

**When something misbehaves on the real printer**

```
[Describe what you did and what the app showed.] Use the superpowers:systematic-debugging skill. Reproduce it as a failing test in the pure core first, then fix it.
```
