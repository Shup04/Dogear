"""Small GTK window opened by the desktop bar."""

from datetime import datetime
from hashlib import sha256
from pathlib import Path

from .brief import date_range
from .desktop import open_location
from .workspace import read_catalog


def _contents(Gtk, brief, root, open_uri, report_error):
    from gi.repository import Pango

    def label(text, *styles):
        widget = Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=46)
        for style in styles:
            widget.add_css_class(style)
        return widget

    def open_folder(button, path, terminal):
        try:
            open_location(root, path, terminal=terminal)
        except (ValueError, OSError) as error:
            report_error(str(error))
        else:
            report_error("")

    def add_folder_actions(actions, path, description):
        for title, app, terminal in (("File manager", "the file manager", False), ("Kitty", "a Kitty terminal", True)):
            button = Gtk.Button(label=title)
            button.set_tooltip_text(f"Open {description} in {app}")
            button.connect("clicked", open_folder, path, terminal)
            actions.append(button)

    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                   margin_start=18, margin_end=18, margin_top=16, margin_bottom=16)
    body.append(label(date_range(brief), "heading"))
    if brief.get("needs_login"):
        login = label("Moodle needs sign-in. To sign in and refresh, run this from the Dogear checkout:\n"
                      "python3 -m dogear moodle sync --archive --incremental")
        login.set_selectable(True)
        body.append(login)

    overdue = brief["overdue"]
    week = brief["items"]
    next_due = brief.get("next_due")
    max_height = 180 if overdue and (week or next_due) else 336

    def section(title, entries):
        body.append(label(title, "heading"))
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        for item in entries:
            details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                              margin_start=12, margin_end=12, margin_top=10, margin_bottom=10)
            details.append(label(item["title"], "heading"))
            details.append(label(f"{item['course']}  ·  {item['when']}", "dim-label"))
            actions = Gtk.Box(spacing=6, halign=Gtk.Align.START)
            if item.get("url"):
                moodle = Gtk.Button(label="Moodle")
                moodle.set_tooltip_text("Open assignment in Moodle")
                moodle.connect("clicked", lambda button, url: open_uri(url), item["url"])
                actions.append(moodle)
            if item.get("folder"):
                add_folder_actions(actions, item["folder"], "the assignment folder")
            if actions.get_first_child():
                details.append(actions)
            row = Gtk.ListBoxRow(activatable=False, selectable=False, child=details)
            rows.append(row)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                    propagate_natural_height=True, max_content_height=max_height, child=rows)
        body.append(scroll)

    if overdue:
        section(f"Overdue ({len(overdue)})", overdue)
    if week:
        section("Due this week", week)
    else:
        body.append(label("Nothing upcoming this week" if overdue else "Nothing due this week", "title-3"))
        if next_due:
            section("Next deadline", [next_due])

    body.append(Gtk.Separator())
    footer = Gtk.Box(spacing=6)
    archive = label("Archive", "heading")
    archive.set_hexpand(True)
    footer.append(archive)
    moodle_dir = root / "Moodle"
    add_folder_actions(footer, moodle_dir if moodle_dir.is_dir() else root, "the archive")
    body.append(footer)
    if brief.get("last_sync"):
        synced = datetime.fromisoformat(brief["last_sync"]).astimezone()
        body.append(label(f"Last synced {synced:%b %d, %H:%M}", "caption", "dim-label"))
    return body


def show_panel(root):
    """Present the weekly agenda, refreshing the same window on later clicks."""
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk, Gio, GLib, Gtk
    except (ImportError, ValueError) as error:
        raise ValueError("The Dogear panel requires GTK 4.10+ and Python GObject bindings.") from error
    if not hasattr(Gtk, "UriLauncher"):
        raise ValueError("The Dogear panel requires GTK 4.10 or newer.")
    if not Gtk.init_check() or Gdk.Display.get_default() is None:
        raise ValueError("Open the Dogear panel from a graphical desktop session.")

    from .brief import weekly_brief

    root = Path(root).expanduser().absolute()
    workspace_id = sha256(str(root.resolve()).encode()).hexdigest()[:16]
    app = Gtk.Application(application_id=f"org.dogear.Agenda.w{workspace_id}")
    GLib.set_application_name("Dogear")

    def activate(application):
        existing = application.get_active_window()
        if existing:
            existing.refresh()
            existing.present()
            return

        window = Gtk.ApplicationWindow(application=application, title="Dogear · Weekly agenda",
                                       default_width=420, resizable=False)
        window.set_icon_name("x-office-calendar-symbolic")
        titlebar = Gtk.HeaderBar()
        titlebar.set_title_widget(Gtk.Label(label="Weekly agenda", css_classes=["heading"]))
        window.set_titlebar(titlebar)
        close = Gio.SimpleAction.new("close", None)
        close.connect("activate", lambda *_: window.close())
        window.add_action(close)
        application.set_accels_for_action("win.close", ["Escape", "<Control>w"])

        message = Gtk.Label(visible=False, wrap=True, max_width_chars=46, xalign=0,
                            margin_start=18, margin_end=18, margin_bottom=14)

        def report_error(text):
            message.set_text(text)
            message.set_visible(bool(text))

        def opened(launcher, result):
            try:
                launcher.launch_finish(result)
            except GLib.Error:
                report_error("Could not open this link with your desktop’s default application.")

        def open_uri(uri):
            message.set_visible(False)
            Gtk.UriLauncher.new(uri).launch(window, None, opened)

        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        layout.append(message)
        window.set_child(layout)
        last = None

        def refresh():
            nonlocal last
            try:
                brief = weekly_brief(read_catalog(root), root)
            except (ValueError, OSError) as error:
                if last is not None:
                    layout.remove(layout.get_first_child())
                    last = None
                report_error(f"Could not read your agenda. {error}")
                return True
            if brief != last:
                if last is not None:
                    layout.remove(layout.get_first_child())
                layout.prepend(_contents(Gtk, brief, root, open_uri, report_error))
                message.set_visible(False)
                last = brief
            return True

        window.refresh = refresh
        refresh()
        timer = GLib.timeout_add_seconds(60, refresh)
        application.connect("shutdown", lambda *_: GLib.source_remove(timer))
        window.present()

    app.connect("activate", activate)
    return app.run([])
