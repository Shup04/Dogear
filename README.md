# Dogear

Dogear is a local school planner for Linux. A course keeps its original materials, working files and notes in ordinary folders. An assignment can point to a specific page in a textbook, a slide in a deck, or a passage in your notes.

The application lives in this repository. Your school files and their portable catalog belong in a separate, private workspace.

## Sync from TRU Moodle

From this checkout, use Python 3.11+ and Node.js 22+. Setup installs the pinned Moodle MCP release and its Chromium browser for your user account. Dogear calls the connector directly.

```sh
python3 -m dogear moodle setup
python3 -m dogear moodle sync --files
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
| Files and other content | `--files` copies attachments with discoverable Moodle file URLs into Resources and links them to the activity. TRU's browser-session listings usually expose activity links only. Mobile-service connections can also expose assignment instructions, page text, attachments and announcements. |

`show "Activity title"` displays the Moodle link and available details. `moodle status` shows the connection mode, last sync and incomplete reports. Dogear keeps the last successful data when a source is temporarily unavailable. The upstream deadline tool provides at most 50 calendar events per requested window. Dogear also reads assignment and quiz reports directly. Use `agenda --upcoming` or `waybar --upcoming` to hide past deadlines from earlier courses.

For course materials, `list --course "COURSE CODE"` lists the linked items. If a course offers **More → Download course content** in Moodle, you can also save its ZIP in the course's Resources folder. Availability depends on school and instructor settings. [Moodle student download guide](https://docs.moodle.org/502/en/Download_course_content)

The workspace holds your private course records. The connector keeps its browser profile and reusable session under `~/.config/moodle-mcp` by default. Keep this location outside Git. The connector bundle is installed under `~/.local/share/dogear` by default. To use your own compatible executable, set `DOGEAR_MOODLE_MCP` to its path. [Connector release and coverage](https://github.com/college-things/moodle-mcp/tree/v1.2.1)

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

## Waybar

Add `custom/dogear` to one of your Waybar module lists and include this module definition in the bar configuration. This example runs directly from the checkout in `~/repositories/dogear`.

```jsonc
"custom/dogear": {
  "exec": "PYTHONPATH=\"$HOME/repositories/dogear\" python3 -m dogear waybar",
  "return-type": "json",
  "interval": 60,
  "max-length": 48
}
```

The bar shows the first open deadline and the tooltip lists up to five. An unreadable workspace has a distinct error state. If you install this project in a Python environment, its `dogear` executable supports the same commands from any directory.

## Data and integrations

- **Private Git backup.** The versioned `.dogear.json` catalog contains courses, items, deadlines and directed links. Paths are relative to the workspace, so you can commit it alongside the files you choose in a separate private repo. After cloning, give the workspace root owner-only permissions (`chmod 700` on that directory) and run `init` there with `dogear --workspace . init` to restore empty course folders. Git checkouts apply their own file permissions. Keep Moodle credentials, calendar subscription secrets and API keys in local credential storage.
- **Assignment context.** `show ITEM --json` returns the item, its course, its references and its backlinks. Codex or another local consumer can use that output from the private workspace and read the listed files. `agenda --json` exposes the same deadlines as the bar.
- **Graph consumers.** `graph` exports the whole versioned catalog as JSON. Each item has a stable ID. Each link has a source, a target and an optional locator within the target. A future map can render those connections directly. A Lecture Asides importer could link instructor remarks to transcript timestamps. An OpenAI API integration could suggest a textbook page for you to review before saving the citation.

## Development

```sh
python3 -m unittest discover -s tests
```
