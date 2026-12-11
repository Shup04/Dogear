"""Look up course records and assemble an item's immediate reading list."""


def select_course(data, name):
    return _select(data["courses"], name, ("path", "code"), "course")


def select_item(data, name):
    return _select(data["items"], name, ("title",), "item")


def _select(rows, name, fields, kind):
    for row in rows:
        if row["id"] == name:
            return row
    matches = [
        row for row in rows
        if any(row[field].casefold() == name.casefold() for field in fields)
    ]
    if not matches:
        raise ValueError(f"Unknown {kind} {name!r}. Use 'list' to see available records.")
    if len(matches) > 1:
        ids = ", ".join(row["id"] for row in matches)
        raise ValueError(f"Ambiguous {kind} {name!r}. Use an ID from 'list' ({ids}).")
    return matches[0]


def item_context(data, item):
    items = {row["id"]: row for row in data["items"]}
    references = []
    referenced_by = []
    for link in data["links"]:
        if link["source"] == item["id"]:
            references.append({"item": items[link["target"]], "locator": link["locator"]})
        elif link["target"] == item["id"]:
            referenced_by.append({"item": items[link["source"]], "locator": link["locator"]})
    course = next(row for row in data["courses"] if row["id"] == item["course"])
    return {"course": course, "item": item, "references": references, "referenced_by": referenced_by}


def describe(context):
    item = context["item"]
    lines = [f"{context['course']['path']} · {item['title']} ({item['kind']})"]
    if item["status"]:
        lines.append(f"Work status: {item['status']}")
    if item["due"]:
        lines.append(f"Due: {item['due']}")
    if item["path"]:
        lines.append(item["path"])

    if "moodle" in item:
        source = item["moodle"]
        lines.append(f"Last seen in Moodle: {source['last_seen']}")
        if source.get("url"):
            lines.append(source["url"])
        if source.get("due") and item["due"] != source["due"]:
            lines.append(f"Moodle deadline: {source['due']}")
        for field, label in (("due_text", "Published due date"), ("closes_text", "Closes"),
                             ("submission_status", "Moodle submission"), ("grade", "Grade"),
                             ("feedback", "Feedback"), ("instructions", "Instructions")):
            value = source["details"].get(field)
            if isinstance(value, (str, int, float)) and value != "":
                text = "".join(char for char in str(value) if char.isprintable() or char == "\n")
                lines.append(f"{label}: {text}")

    if saved := context.get("archive"):
        lines.extend(("", f"Offline archive · {saved['status']}"))
        for file in saved["files"]:
            lines.append(f"  {file['role'].replace('_', ' ')} · {file['path']}")
        for path in saved["revisions"]:
            lines.append(f"  Earlier copy · {path}")
        lines.extend(f"  {issue}" for issue in saved["issues"])

    for heading, key in (("References", "references"), ("Referenced by", "referenced_by")):
        entries = context[key]
        if entries:
            lines.extend(("", heading))
        for entry in entries:
            related = entry["item"]
            location = f" · {entry['locator']}" if entry["locator"] else ""
            lines.append(f"  {related['title']}{location}")
            if related["path"]:
                lines.append(f"    {related['path']}")
    return "\n".join(lines)
