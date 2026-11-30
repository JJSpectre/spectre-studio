# Instructions for AI assistants

Read docs/private/HANDOFF.md and docs/private/DESIGN_SPEC.md before doing anything.
(They're private and not in Git. If they're missing, ask the user for them instead of guessing.)

## Working rules
1. **Plan first.** Explore the code, write a plan, and get the user's approval before editing anything.
2. **Mockup first for any UI change.** Make a static HTML mockup from the app's own CSS, with example data and a
   "MOCKUP" tag. The user reviews it before any code is planned.
3. **One edit at a time.** Each change is a small diff with a plain explanation, approved before it's applied.
   Don't edit project files with scripts or bulk replacements.
4. **Test on copies first.** Use a scratch folder with temporary notes, index and saved chats. Never change the real
   notes, index or saved chats while testing. After applying the real edits, check that the files match the tested copy.
5. **Never load, switch or eject a model in LM Studio without asking.** Use a model the user already loaded, or mock it.
6. **Private data stays out of Git.** Notes, the index, saved chats, file lists, logs and `docs/private/` are ignored.
   Check `.gitignore` before adding anything that could hold them.
7. **The user commits.** Don't commit or push.
8. **Report honestly.** Say what was tested and what wasn't, show failures as failures, and keep mistakes in a test
   separate from bugs in the app.
