# Instructions for AI assistants

Read docs/private/HANDOFF.md and docs/private/DESIGN_SPEC.md before doing anything.
(They're private and not in Git. If they're missing, ask the user for them instead of guessing.)

## Working rules
1. **Plan first.** Explore the code, write a plan, and get the user's approval before editing anything.
2. **Mockup first for new screens and big layout changes.** Make a static HTML mockup from the app's own CSS, with
   example data and a "MOCKUP" tag. The user reviews it before any code is planned. Small UI changes need no mockup:
   show screenshots of the built result instead. (Changed by the user on 2026-12-12.)
3. **One edit at a time.** Each change is a small diff with a plain explanation, approved before it's applied.
   Don't edit project files with scripts or bulk replacements.
4. **Small, low-risk changes go straight to the branch; risky ones are tested on copies first.**
   - Small, low-risk changes: edit the real files on the branch, still one approved diff at a time (Git is the safety
     net). Add the new test first and run it to show it fails, then apply the code change and run the full suite.
   - Risky changes are built and tested on a scratch copy first: anything touching the index, deleting or moving files,
     the user's notes, or anything else that could lose data. Use temporary notes, index and saved chats, and after
     applying the real edits, check that the files match the tested copy.
   - Page tests start the real server, whose root holds the real notes, index and saved chats, so they always run on a
     scratch copy of the branch files.
   - Never change the real notes, index or saved chats while testing.
5. **Spectre Studio may load and switch models automatically** when a role is set to Automatic. It shows which model
   it's loading and why, never ejects a "Keep loaded" model, and never loads more than fits in VRAM and RAM. A role set
   to a specific model still asks first. Claude may load and eject models in LM Studio for tests the user has approved;
   otherwise use a model the user already loaded, or mock it. (Changed by the user on 2026-12-14; it used to be "never
   load, switch or eject a model without asking".)
6. **Private data stays out of Git.** Notes, the index, saved chats, file lists, logs and `docs/private/` are ignored.
   Check `.gitignore` before adding anything that could hold them.
7. **The assistant commits and pushes** finished, approved and tested steps on the working branch, with a message that
   says what was tested (rule 9). Show `git status` first and stage files by name. Never force-push, rewrite history, or
   merge into `main` without asking. (Changed by the user on 2026-12-12; the user used to commit.)
8. **Report honestly.** Say what was tested and what wasn't, show failures as failures, and keep mistakes in a test
   separate from bugs in the app.
9. **Record what was tested.** Every commit message and every "Changes since handoff" line in HANDOFF.md says what was
   tested, or "not tested" / "not recorded" when nothing was.
10. **Model-agnostic.** Nothing assumes a particular model, Qwen included. Any model in LM Studio is picked up
    automatically, and features check capabilities (vision, tool use), never names. Test new features with a second
    model when possible, but only one the user already loaded (rule 5).
