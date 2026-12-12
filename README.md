# Dogear

Dogear is a local school planner for Linux. A course keeps its original materials, working files and notes in ordinary folders. An assignment can point to a specific page in a textbook, a slide in a deck, or a passage in your notes.

The application lives in this repository. Your school files and their portable catalog belong in a separate, private workspace.

## Open the workspace

Build the browser interface once from the checkout with Node.js 22+ and npm. Run Dogear with Python 3.11+.

~~~sh
npm ci --ignore-scripts
npm run build
python3 -m dogear
~~~

Dogear opens [the local workspace](http://127.0.0.1:7842/) in your browser. The desktop launcher described below also opens it with `dogear-desktop`. With a prebuilt wheel, run `dogear` directly. Close the server with Ctrl+C in the launching terminal. A second launch reuses the matching server. For a separate library or port, use `python3 -m dogear --workspace ~/Documents/AnotherLibrary web --port 0 --no-open`.

### Explore the graph

Dogear reads your local archive in the background when you open or refresh the workspace. Start with the graph or keep writing while the scan runs. Drag to rotate, scroll to zoom and select a course to spread out its materials. Double-click a document to open it.

- **Dashed orange lines** show suggestions. Select one to check both sources. **Save link** keeps the passages in your catalog. **Dismiss** hides that match and **Dismissed** lets you restore it.
- **Solid purple lines** show saved links and citations in your drafts. Select a linked document and choose a gold diamond to visit a page, slide or timestamp.
- **Across courses** adds stronger matches between subjects. By default suggestions stay within each course. Explicit links between courses remain visible when both courses are in view.
- **The connection count** opens the list. Filter by topic, title or course to highlight matches on the graph. Press Enter to inspect the first result. Expand the searchable text count to check missing or incomplete sources. Use **Saved only** to hide suggestions or **Course spokes** to show course membership.

The graph ranks shared phrases, distinctive terms and references such as “lab four” to “Lab 4”. It limits each material to three suggestions within its course and one across courses. Title matches need supporting text in a different material. Treat this as a shortlist. **Find more evidence** and **Lecture remarks** let you investigate beyond it.

### Organize courses

Explorer groups courses by **Current**, **Upcoming**, **Past** and **Undated** using Moodle enrollment dates and completion status. Without enough date information, a course stays undated. Change **By period** to sort by name, code or folder. The period selector above the graph filters the map independently.

Choose **Edit course** from a course menu or press F2 on the course in Explorer. Set a personal display name or override the period. **Use defaults** restores automatic naming and dates after saving. These settings survive sync without renaming folders or changing Moodle. Search accepts original codes and personal names.

### Connect Lecture Asides

Open **Lecture Asides** under Collections or in a course. Choose the Dogear course and link each lecture you want to include. Linked lectures appear in a separate group in that course. Dogear reads published notes, keynotes, remarks, transcripts and MP3s in place. Open the lecture beside a draft to replay timestamps and cite passages. Use **Reload lecture from vault** or refresh the workspace after changing the exports.

If `lecture-asides-control` is installed in `~/.local/bin` or on Dogear’s `PATH`, choose a course, enter an optional title and select **Start recording**. Lecture Asides records from the microphone and Dogear links the lecture to that course immediately. Closing the picker leaves the recording running. Use the **REC** timer in Dogear’s status bar to bookmark a moment or stop recording. You can also stop from Waybar or the Lecture Asides web app.

Choose **Open in Lecture Asides** after stopping or use the external link in a lecture to transcribe the recording and generate notes. This starts or reuses the local Lecture Asides web app on port 7843. The recording controls are optional. You can still link and read existing lectures without installing the command.

Dogear follows the vault configured in Lecture Asides, falling back to `~/Documents/Lecture Asides`. The `LECTURE_ASIDES_VAULT` environment variable overrides this location. Only linked lectures participate in search and matching. The catalog holds a reference and title. Saving a connection also stores the quoted evidence. Dogear keeps lecture text out of its disk index.

Remove saved links to a lecture before unlinking it. Unlinking leaves the vault untouched. Inline citations to that lecture become available again when you link it back to the same course.

### Study and write

1. Open a course in **Explorer**, use **+** to create one, or right-click a course to browse its catalog. Import files or drop them on a folder. **Resources** protects originals, **Notes** holds notes and **Work** holds assignments. Open an existing unregistered file and choose **Add to graph** to include it in course search without copying it.
2. Select a point or open **Connections** in a document. Inspect the two quoted passages before choosing **Save link** or **Dismiss**. **More evidence** reveals weaker and dismissed matches. Choose another course to widen the search. The plus beside **Saved links** adds a manual reference. **Lecture remarks** also shows possible asides without a matching document. Expand the coverage summary to check extraction issues.
3. Open **Upcoming assignments** and choose **Start draft** on an assignment without an editable file. The new Markdown file goes in Work and links to the assignment. The deadline remains on the original. **Mark done** changes your local status only. Submit your work through Moodle.
4. Right-click a file to pin it, add it to **Exam prep**, move it or open it beside another tab. Moving a file through Dogear preserves its catalog ID and copies pasted images when necessary. Check any handwritten relative links after moving a draft.
5. In **Write**, type `[[` for citation suggestions based on the current sentence or a search term. A citation inserts a Markdown link back to the material. Saving the draft adds it to the graph. Removing the citation removes that reference on the next scan. Switch to **Preview** or show both panes to check tables, equations and code. Paste or drop an image into a draft. Print to PDF through the browser's print dialog.

Edits autosave to ordinary UTF-8 text and Markdown files up to 8 MiB. If a different program changes a file, download your draft before reloading the disk copy. Web imports accept up to 512 MiB per file. For larger files use the CLI. Pins, recent files, exam prep, reading positions and view settings stay in this browser. Refresh the workspace after an external sync.

| Shortcut | Action |
| --- | --- |
| Ctrl K or / outside the editor | Search files, passages or questions |
| Ctrl Shift F | Search while writing |
| Ctrl Shift E or Ctrl Shift L | Toggle Explorer or Connections |
| Ctrl S, Ctrl B, Ctrl I, Ctrl K in Write | Save, bold, italic, insert a link |
| Ctrl F in the PDF reader | Search the document |
| Arrows, Page Up / Down, Enter, Home on the graph | Rotate, browse, open, reset |
| Shift Page Up / Down on the graph | Browse connections |
| F2 on a course in Explorer | Edit its name or period |
| ? outside the editor | Keyboard help |

### Study chat with Codex

Choose **Chat** in the top bar to study beside a document. Dogear uses the [Codex CLI](https://developers.openai.com/codex/cli/) and your ChatGPT sign-in. Check `codex login status` or run `codex login` and choose ChatGPT. Dogear looks for `codex` on its PATH, then in `~/.local/bin`. Reload the page after installing it. Chat uses your Codex allowance and requires internet access.

- Choose an open file, an item or a course. **No materials** lets you ask general questions without sharing library excerpts. Each choice has its own conversation. Switching tabs or following a citation keeps the selected source.
- Highlight text in a registered file and click the chat icon beside its path to put the passage in an editable question. You can also ask about a specific location, such as “Explain pages 12–14”, “What does slide 8 mean?” or “What happens at 11:21?” in a timestamped transcript.
- Press Enter to send and Shift+Enter for a new line. Replies appear as Codex writes them. If the installed CLI lacks streaming support, Dogear waits for the full answer. **Stop** cancels the pending reply and restores your draft.
- Select a numbered citation to open its source. Expand **source excerpts** to check the text. A summary samples the material and can miss details, especially in long documents or scanned pages.
- Open **Practice**, enter a topic or use the selected material, then choose **Start quiz**. Answer in chat and read the feedback. Mark **Got it** or **Needs practice** before moving to the next question. Choose **End quiz** to retry topics marked for review in this chat.
- Choose **Save to notes** under a reply to review the question, answer and source links. Edit the course, filename and text before saving a new Markdown note.
- **New chat** starts fresh and keeps the previous conversation. Use the clock button for **Chat history** to search, reopen or delete chats. Deleting a chat leaves saved course notes intact.

Dogear saves completed exchanges, source excerpts and practice progress in this browser for the current workspace and server address, including the port. Drafts are temporary. If browser storage is unavailable, chats last only until you reload or close the tab.

Sending a message shares the question, up to six previous exchanges and up to six excerpts with OpenAI. Each excerpt includes its title, location and up to 1,200 characters of text. Item and course excerpts can include private notes, submissions and feedback. Choose material you have permission to share. Dogear starts an ephemeral [Codex app server](https://developers.openai.com/codex/app-server/) thread or [Codex CLI session](https://developers.openai.com/codex/noninteractive/) in a temporary folder with shell commands and web search disabled. Global Codex instructions can still apply. Opening the panel, searching and writing do not send messages to Codex.

### Reading and search

PDF viewing uses bundled PDF.js. Searching PDFs for connections needs Poppler's `pdftotext`. Office previews need LibreOffice and Bubblewrap under `/usr/bin` with working user and network namespaces. Dogear converts a private copy in isolation. If that fails, download the original or import a PDF export. Audio and video formats depend on browser support. For replay, give a timestamped transcript the same filename stem as its recording in the same course, or link the recording explicitly. Dogear does not transcribe raw recordings or run OCR.

**Passages** ranks actual text in one course, including related terms learned from nearby words. Use double quotes to look for a literal phrase. **Ask** returns sources even without a language model. To generate answers, run a trusted local chat server separately and launch Dogear with `python3 -m dogear web --local-ai 8080 --ai-model NAME`. Replace the port and model name with the ones your server accepts. Only **Ask** sends your question and up to six excerpts to `127.0.0.1` at `/v1/chat/completions`. Verify generated answers against the numbered sources. No model is installed or downloaded by Dogear.

The server binds to IPv4 loopback for a trusted single-user computer. Other processes on that machine can reach it. Keep the port private. The app bundles its scripts, fonts and styles locally and reads the last available Moodle archive. Use the terminal for sign-in and sync.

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

`show` lists the cited items, locations and available file paths. Open the textbook's record to see which assignments use it. You can refer to items by title and courses by code or personal name. Codes and folder paths take priority over personal names. When two match, `list` shows their IDs and course folders. A link keeps working when the item's title or attached path changes in the catalog. Use `unlink` with the same two items and locator to remove a citation.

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

## Find connections between materials

Start with an assignment, note or resource. Dogear compares passages in the same course and prints up to five suggestions. Each includes a reason, both excerpts and their locations. Use `--course` to distinguish identical titles or to see the strongest pairs for a whole course.

```sh
python3 -m dogear connections "Lab 1"
python3 -m dogear connections "Lab 1" --course "PHYS 101" --issues
python3 -m dogear connections "Lab 1" --include-course "MATH 101" --limit 10
python3 -m dogear connections --course "PHYS 101" --json
```

The scan uses registered files, saved Moodle instructions and feedback, and current local archive files. It skips hidden activities, bookmarks and old revisions. To supply your own materials, use `add … --file` or `attach` as above. For example, register a PowerPoint deck as a resource and a transcript as a note.

```sh
python3 -m dogear add "PHYS 101" resource "Oscillations" --file ~/Downloads/oscillations.pptx
python3 -m dogear add "PHYS 101" note "Tuesday transcript" --file ~/Downloads/tuesday.vtt
python3 -m dogear connections "Lab 1" --all
python3 -m dogear connections --course "PHYS 101" --remarks --all
python3 -m dogear connections --course "PHYS 101" --search "small angle" --all
```

- **Review a short list.** Explicit references such as “for lab three” rank highly when an item is titled “Lab 3”. Other matches use shared terms and word pairs, with less weight for common course vocabulary. The default list groups each pair of items and flags additional possible remarks. Use `--all` on an item for more passages and weaker leads. At course scope it shows one result per candidate pair.
- **Check what might have been missed.** `--remarks` looks for cues about assessments, exceptions and changes in notes, timed passages and presenter notes, even without a matching document. `--search` looks for a literal phrase within passages regardless of score. Both can be limited to one item. Matching uses local English word rules and can miss paraphrases, transcription errors and remarks without recognizable cues. Check the quoted context, particularly for exclusions and corrections.
- **Decide what to keep.** Repeat the same command with `--save CODE`, replacing `CODE` with a result’s short code. This creates a regular link from the first item to the second. `show` and `graph` include a snapshot of the evidence at the time of review. Remove it with `unlink` and its exact locator. `--dismiss CODE` hides a specific passage match in either direction. Use `--all` to see dismissed suggestions and `--restore CODE` to bring one back. Scanning alone leaves the catalog unchanged.
- **Check coverage.** `--issues` lists unreadable files, missing material and pages or slides without readable words. Searchable PDFs require Poppler’s `pdftotext`. Page numbers count from the first page of the file. PPTX includes speaker notes. DOCX, ODT, Markdown and plain text are also supported. For recordings, add a Lecture Asides transcript or Remarks Markdown file, SRT, VTT or Whisper JSON with timestamped segments. Dogear does not transcribe raw media or read text inside images. Diagrams, equations and scans can be missed even on pages containing some text.

Matching runs locally. Repeating the command picks up new and edited files. Dogear caches extracted text from course files in the private workspace under `.dogear-index/`. Keep that folder out of Git and remove it if you want to discard cached text, including text from files you removed. `--no-cache` bypasses cache reads and writes for the command. Treat JSON output and saved excerpts as private course material.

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
- **Graph consumers.** `graph` exports the versioned catalog as JSON. Each item has a stable ID. Each link has a source, a target and an optional locator within the target. Saved suggestions include evidence snapshots. The browser also derives unsaved suggestions and inline citations from current files. Those stay outside the catalog export.

## Development

Run `npm run build` after changes to `dogear/web/` and before packaging a wheel. The generated `dogear/web_assets/` directory stays out of Git. Browser checks use synthetic data and require Playwright Chromium.

```sh
python3 -m unittest discover -s tests
npx playwright install chromium
npm run test:web
```
