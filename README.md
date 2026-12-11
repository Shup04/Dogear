# Dogear

Dogear is a local school planner for Linux. A course keeps its original materials, working files and notes in ordinary folders. An assignment can point to a specific page in a textbook, a slide in a deck, or a passage in your notes.

The application lives in this repository. Your school files and their portable catalog belong in a separate, private workspace.

## Sync from TRU Moodle

From this checkout, use Python 3.11+ and Node.js 22+. Setup installs the pinned Moodle MCP release and its Chromium browser for your user account. Dogear calls the connector directly.

```sh
python3 -m dogear moodle setup
python3 -m dogear moodle sync --archive
python3 -m dogear moodle archive-status --issues
python3 -m dogear moodle status
python3 -m dogear agenda --upcoming
python3 -m dogear moodle grades
```

On first sync, a Chromium window opens at TRU Moodle. Use **Log in**, finish the normal university sign-in and MFA, then return to the terminal and press Enter. Later syncs reuse the session. If it expires, an interactive sync offers sign-in again. Use `moodle login` to sign in ahead of an unattended sync.

Your workspace defaults to `~/Documents/Dogear`. If you previously exported a demo workspace, pass `--workspace ~/Documents/Dogear` **before** `moodle` or any other command. Real courses appear under `Moodle/<course code>/`. Refreshes match Moodle course and activity IDs and keep your local files, links and personal work status.

| Source | What you can read |
| --- | --- |
| Enrollment and course outline | Current courses, sections, activities and links back to Moodle |
| Assignments and quizzes | Available dates, submission status, marks and activity details. The agenda uses exact, timezone-aware deadlines. Human-readable dates are available in the item details when Moodle supplies only text. |
| Gradebook | Course totals, grade items and available feedback. Use `moodle grades --course "COURSE CODE"` or `moodle report "COURSE CODE"` for the saved report. |
| Files and other content | With a saved browser sign-in, `--archive` opens File, Folder, Page, URL and Assignment activities. It saves available originals, assignment instructions, your own visible submissions, and published feedback. For mobile-service connections, `--files` copies attachments advertised directly in the reports. |

`show "Activity title"` displays the Moodle link and available details. `moodle status` shows the connection mode, last sync and incomplete reports. Dogear keeps the last successful data when a source is temporarily unavailable. The upstream deadline tool provides at most 50 calendar events per requested window. Dogear also reads assignment and quiz reports directly. Use `agenda --upcoming` or `waybar --upcoming` to hide past deadlines from earlier courses.

For course materials, `list --course "COURSE CODE"` lists the linked items. If a course offers **More → Download course content** in Moodle, you can also save its ZIP in the course's Resources folder. Availability depends on school and instructor settings. [Moodle student download guide](https://docs.moodle.org/502/en/Download_course_content)

The workspace holds your private course records. The connector keeps its browser profile and reusable session under `~/.config/moodle-mcp` by default. Keep this location outside Git. The connector bundle is installed under `~/.local/share/dogear` by default. To use your own compatible executable, set `DOGEAR_MOODLE_MCP` to its path. [Connector release and coverage](https://github.com/college-things/moodle-mcp/tree/v1.2.1)

### Browse your offline archive

Open a course under `~/Documents/Dogear/Moodle/`. Each activity folder includes its Moodle ID so that two assignments with the same name stay distinct.

| Within a course | What goes there |
| --- | --- |
| `Resources/Moodle/<activity>/` | Handouts, slides, folder contents, instructions, visible feedback and bookmarks |
| `Work/Submitted/<assignment>/` | Copies of your submitted files and online text exposed on the assignment page |
| `Work/` and `Notes/` | Your editable drafts and notes |

Run `python3 -m dogear show "Activity title"` to see each saved path and any gaps. `moodle archive-status --issues` lists incomplete activities and counts hidden items separately. Dogear reads visible folders on their own activity page or within their course section. It skips hidden activities. External links remain bookmarks. The `moodle_only_links` count identifies bookmarks that depend on Moodle, including protected links whose launch URLs may contain private parameters. Quiz attempts and forum discussions fall outside the material archive. Files you already saved remain available when a course disappears from Moodle.

Archive copies are read-only. A changed file gets a new revision beside the original. The private `.dogear-archive/` folder records paths, checksums and progress after each activity. Include its JSON files if you back up or move the workspace. A normal sync resumes after an interruption. Use `moodle sync --archive --incremental --retry-incomplete` to revisit just the incomplete activities ahead of their next scheduled check, along with anything new or due for refresh.

### Refresh hourly on Linux

The supplied systemd user timer uses the checkout at `~/repositories/dogear` and workspace at `~/Documents/Dogear`. From the checkout, run

```sh
systemctl --user link "$PWD/integrations/systemd/dogear-sync.service" "$PWD/integrations/systemd/dogear-sync.timer"
systemctl --user daemon-reload
systemctl --user enable --now dogear-sync.timer
systemctl --user list-timers dogear-sync.timer
```

The timer runs an incremental sync every hour while your user manager is running and catches up after a missed run. Dogear checks enrollment every time, so newly listed courses appear automatically. Recent reports for completed or long-ended courses can be reused for seven days. Visible changes in an activity's metadata trigger a material check. Other checks are spaced hourly for current assignments, daily for other current materials and weekly for older material.

Opening activities can mark them viewed in Moodle. The archive reads one page or attachment at a time, spaces requests, and honors server backoff. Use `journalctl --user -u dogear-sync.service -n 25` to see the last run. If Moodle asks for sign-in, run `python3 -m dogear moodle login` from the checkout, then `systemctl --user start dogear-sync.service`. To pause the hourly schedule, use `systemctl --user disable --now dogear-sync.timer`.

## Enter a course manually

Run these commands from the checkout with Python 3.11 or later. The core uses the Python standard library. `init` creates `~/Documents/Dogear` with owner-only access. Set `DOGEAR_WORKSPACE` or pass `--workspace PATH` before a command to choose a different location.

```sh
python3 -m dogear init
python3 -m dogear course "Winter 2027" "PHYS 101"
python3 -m dogear add "PHYS 101" assignment "Lab 1" --due "2027-01-22T23:59-08:00"
python3 -m dogear add "PHYS 101" resource "Mechanics"
python3 -m dogear add "PHYS 101" note "Monday's lecture"
python3 -m dogear link "Lab 1" "Mechanics" --at "Chapter 3, pp. 42–45, exercise 8"
python3 -m dogear link "Lab 1" "Monday's lecture" --at "18:42"
python3 -m dogear show "Lab 1"
```

`show` lists the cited items, locations and available file paths. Open the textbook's record to see which assignments use it. You can refer to items by title and courses by code. When two match, `list` shows their IDs and course folders. A link keeps working when the item's title or attached path changes in the catalog. Use `unlink` with the same two items and locator to remove a citation.

### Add real files when you have them

Use `attach` to give an existing record a file. To create a record and import its file together, use `add … --file PATH`. These examples use a textbook and draft in your Downloads folder.

```sh
python3 -m dogear attach "Mechanics" ~/Downloads/mechanics.pdf
python3 -m dogear attach "Lab 1" ~/Downloads/lab-1.odt
```

```text
~/Documents/Dogear/
  .dogear.json
  Winter 2027/PHYS 101/
    Resources/mechanics.pdf
    Work/lab-1.odt
    Notes/
```

An external resource gets a read-only copy. Assignments and notes get writable copies. Importing a blank worksheet as a resource and attaching it to an assignment gives you an original and a draft. Existing files already in the correct course folder register in place, preserving permissions. An occupied destination is reported so you can choose a new filename. After moving an attached file by hand, use `attach` to record its new location.

### Daily use

```sh
python3 -m dogear agenda
python3 -m dogear due "Lab 1" "2027-01-25T12:00-08:00"
python3 -m dogear status "Lab 1" done
```

The agenda shows open assignments with deadlines, in local time. Use `due ITEM clear` to remove a local deadline and `status ITEM open` to reopen work. Personal progress stays separate from Moodle’s submission and grading records. Confirmed Moodle submissions drop out of the open agenda.

## Desktop agenda

The calendar widget reads the local workspace once per minute. Hover for deadlines or click for overdue work and the next seven days. Overdue assignments appear newest first. Dogear skips past deadlines from courses Moodle marks completed or ended, and skips work marked done or confirmed submitted or completed. If you finished an activity that Moodle still shows as open, use `dogear status "Activity title" done`. On a quiet week the panel also shows the next known deadline.

Choose **File manager** or **Kitty** on an assignment to open its local folder. The **Archive** row offers the same choices for the whole collection. File manager uses Nautilus when installed and falls back to the desktop default. **Moodle** opens the original activity in your browser. From the command line, `dogear open terminal` opens Kitty at the archive and `dogear open terminal ASSIGNMENT_ID` opens it at the assignment. Press Escape to close the panel.

For the desktop integrations, link the launcher once from this checkout. It uses the system Python.

```sh
mkdir -p ~/.local/bin
ln -s "$PWD/integrations/dogear-desktop" ~/.local/bin/dogear-desktop
```

### Noctalia 5.5

Click the calendar icon to unfold the agenda directly below the widget on a top bar. Click it again, click outside, or press Escape to dismiss it. Noctalia draws the panel using the current shell theme. Each monitor shares the same agenda reader. [Noctalia panel behavior](https://docs.noctalia.dev/noctalia/v5.5.0/plugins/development/declarative-ui/)

Install the local plugin, then add the **Dogear** agenda widget to a group in Noctalia’s bar settings.

```sh
mkdir -p ~/.local/share/noctalia/plugins/dogear-agenda ~/.config/noctalia
cp integrations/noctalia/dogear-agenda/* ~/.local/share/noctalia/plugins/dogear-agenda/
cp integrations/noctalia/dogear.toml ~/.config/noctalia/
noctalia msg config-reload
noctalia msg plugins enable dogear/agenda
```

### Waybar

Add `custom/dogear` to a module list and include this definition in your configuration.

```jsonc
"custom/dogear": {
  "exec": "\"$HOME/.local/bin/dogear-desktop\" waybar --week",
  "return-type": "json",
  "interval": 60,
  "max-length": 42,
  "exec-on-event": false,
  "on-click": "\"$HOME/.local/bin/dogear-desktop\" panel"
}
```

The Waybar click command opens the standalone GTK agenda (GTK 4.10+ and PyGObject). Run `python3 -m dogear panel` from the checkout to open it directly. Both bars flag a confirmed Moodle sign-in failure while keeping saved deadlines available. The original `waybar` and `waybar --upcoming` commands are also available.

## Data and integrations

- **Private Git backup.** The versioned `.dogear.json` catalog contains courses, items, deadlines and directed links. Paths are relative to the workspace, so you can commit it alongside the files you choose in a separate private repo. After cloning, give the workspace root owner-only permissions (`chmod 700` on that directory) and run `init` there with `dogear --workspace . init` to restore empty course folders. Git checkouts apply their own file permissions. Keep Moodle credentials, calendar subscription secrets and API keys in local credential storage.
- **Assignment context.** `show ITEM --json` returns the item, its course, its references and its backlinks. Codex or another local consumer can use that output from the private workspace and read the listed files. `agenda --json` exposes the same deadlines as the bar.
- **Graph consumers.** `graph` exports the whole versioned catalog as JSON. Each item has a stable ID. Each link has a source, a target and an optional locator within the target. A future map can render those connections directly. A Lecture Asides importer could link instructor remarks to transcript timestamps. An OpenAI API integration could suggest a textbook page for you to review before saving the citation.

## Development

```sh
python3 -m unittest discover -s tests
```
