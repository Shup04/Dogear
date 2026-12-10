# Dogear

Dogear is a local school planner for Linux. A course keeps its original materials, working files and notes in ordinary folders. An assignment can point to a specific page in a textbook, a slide in a deck, or a passage in your notes.

The application lives in this repository. Your school files and their portable catalog belong in a separate, private workspace.

## First course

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

The agenda shows open assignments with deadlines, in local time. Each deadline keeps its original offset in JSON. Use `due ITEM clear` to remove a deadline and `status ITEM open` to reopen work. The status records your personal progress. Moodle submission and grading are separate events for a future connector.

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

The current release uses manual data entry. The first Moodle integration can populate the same records once TRU browser access and resource discovery are verified on a real course.

## Development

```sh
python3 -m unittest discover -s tests
```
