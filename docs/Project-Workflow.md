# Project Studio development plan

Keep the current five tabs, the two tag sliders and the zoom control. Make details available when needed. Use the existing project code, Directory, catalog, preferences and Work Register. No background service, scheduled Git fetch, new database or assistant-specific project file.

| Phase | Goal | How to verify |
| --- | --- | --- |
| 1. Project checks | Distinguish a broken registration from a stopped app and a failed live check. Show changes since the last comparable run. | Run Quick offline, Functional against a temporary service and Full against a temporary catalog. Introduce and fix a fault. Check the thin rows, change filters and last successful response. |
| 2. Project workspace | Resume a project from either assistant or Directory, including projects with several apps or none. | Open the same project from a member folder and by code. Start two sessions, change a file, finish, then confirm concurrent activity and the saved handoff revision. |
| 3. Coverage and presentation | Find missing folders without adopting archives. Make every project eligible for a factual, reviewed profile. | Review a discovery candidate, dismiss and restore it, then link a disposable folder. Prepare a private profile, edit it, verify review resets and check the exported fields. |
| 4. Everyday use | Get to projects, saved views and recurring actions with fewer clicks. Make consequential edits explicit and reversible. | Use keyboard search from every tab, filter and select multiple projects, change stages, undo the change and reject an outdated edit. Verify a backup receipt and confirm unchanged launch permissions. |

## Local boundaries

The check history describes what Studio observed. A local endpoint check cannot establish that every workflow works. Run the project's own tests during development and record remaining gaps. External website checks are opt-in. Never approve a changed launch command or run a discovered project automatically.

Keep project identities and related links in Directory. Keep session state temporary. Use one explicit handoff per project. Never copy assistant transcripts, account details or credentials. The Work Register remains the authority for agreements, deliverables, time and invoices.

## Use in either assistant

From a registered working folder, begin a change with `studio work start --agent codex` or `studio work start --agent claude`. In this checkout use `python3 studio_cli.py` instead of `studio` to run the source under development. Preserve the returned session ID. A project code or app ID can follow the operation. Use the same selector and working folder throughout. Run `studio work inspect --session ID` before writing if another session overlaps. Re-read files when they change. Finish with `studio work finish --session ID` after the project's own tests. This runs Quick and surfaces issues for the current project. Read-only environments return a snapshot ID that works without persistent writes. Session overlap is visible only to participants sharing writable Studio state. Abandoned sessions expire after one day.

Open a project by name in Directory or with ⌘K. Workspaces open from saved records. Select Refresh to see recent changes from a bounded scan of file names, sizes and modification times, plus local commits where available. This can miss changes with identical metadata. Start and finish do not generate a transcript, handoff, invoice or time entry. To hand off explicitly, review the note in the workspace or run `studio work inspect CODE` and supply the returned revision to `studio work handoff CODE --revision HASH` with the new note on standard input.

## Checks and discovery

Studio cards show process activity. “Running” means Studio can see the managed process. “Port in use” means another listener is present and its identity is unknown. Browsing cards does not request pages from the listed apps. Returning to Studio checks private catalog and gallery revisions and resumes unfinished card checks. Use Reset to refresh activity for visible cards. Launching a card checks the selected app. Use Functional to verify the responses of all running apps together.

If macOS repeatedly asks for Documents access, pause launches. A server started by Studio can trigger a prompt under Studio’s name even after Studio restarts. Check the requesting process and any dashboard tabs polling that server before attributing the prompt to the foreground tab. Check Project Studio under System Settings → Privacy & Security → Files & Folders. If access is already enabled, record the app named by the prompt and the card you just launched. Leave existing services running until you identify the affected one. Changing card size and switching to Portfolio use private previews in Application Support. The local installer and gallery exporter refresh them. After manual gallery edits, run `python3 -m release.gallery_cache` from the Studio checkout and return to Studio. Missing previews leave the default artwork in place.

Quick checks registrations and local files. Functional also contacts registered local endpoints. Full additionally checks media, local Git objects, unlinked sets and backup coverage. Use `studio check --mode full --offline` when network access is unavailable. Web link checks require an explicit `--web`. Scoped histories compare the same mode and network options. Use `--no-history` for a temporary result. In Directory, expand any line, filter on Changed or save your view in the filter menu. Saved filters stay in this browser.

In the private Project Media folder, checks.json can associate each app ID with an HTML title or required JSON fields. Use only expectations you verified against source or a trusted response. The probe reads the registered health endpoint and never loads a command from this file.

```json
{
  "atlas": {"title": "Regional Atlas"},
  "api": {"keys": ["version"], "equals": {"ready": true}}
}
```

Use `studio discover` or Directory → Discover to review candidate folders. A scan uses filenames and directory markers, with limits on entries, depth and time. Check coverage and omissions in the results. Dismiss a suggestion without modifying its folder. Linking inside Documents requires a fresh identity check. Outside Documents, candidates are for review only.

## Profiles and maintenance

Use the workspace profile for a whole project or edit a single app in Portfolio. Whole-project panels are hidden until you choose Show project. Enter actual dates and a role. Review & export shows incomplete entries and the exact text available for export. Approve each profile explicitly. Select reviewed entries to preview or save CV text, case studies in Markdown, or JSON under the private exports folder. A changed profile requires another review. Check rights and accuracy before sharing. The evidence note and launcher metadata are excluded.

In Directory → Folders, use Select to change stages for multiple projects. Filtering removes hidden projects from the selection. Undo checks the current stages before restoring them. A successful `studio backup NEW_FOLDER` records the time and number of files for Full checks. This covers Studio workspace metadata and supported media. Maintain separate backups of project sources, the private Project Media gallery, and the Work Register.
