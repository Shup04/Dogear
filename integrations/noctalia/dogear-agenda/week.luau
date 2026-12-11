local launcher = noctalia.expandPath("~/.local/bin/dogear-desktop")
local visible = false

local function openTarget(kind, id)
    local argv = {launcher, "open", kind}
    if id then table.insert(argv, id) end
    local started = noctalia.runAsync(argv, function(result)
        if result.exitCode ~= 0 then
            noctalia.notify("Dogear", "Could not open this item. Check that it is still available.")
        end
    end)
    if started then
        panel.close()
    else
        noctalia.notify("Dogear", "Could not start the desktop launcher.")
    end
end

local function card(key, children)
    return ui.column({key = key, gap = 7, padding = 12, radius = 11,
                      fill = "surface_container", border = "outline_variant", borderWidth = 1}, children)
end

local function assignment(item, nextUp)
    local content = {}
    if nextUp then
        table.insert(content, ui.label({text = "Next deadline", fontSize = 13, color = "secondary"}))
    end
    table.insert(content, ui.label({text = item.title, fontSize = 15, fontWeight = "semibold", maxLines = 3}))
    table.insert(content, ui.label({text = item.course .. " · " .. item.when, fontSize = 13,
                                   color = "on_surface_variant", maxLines = 2}))
    local actions = {}
    if item.has_url then
        table.insert(actions, ui.button({text = "Moodle", glyph = "external-link", variant = "secondary",
            controlSize = "sm", onClick = function() openTarget("moodle", item.id) end}))
    end
    if item.has_folder then
        table.insert(actions, ui.button({text = "Folder", glyph = "folder", variant = "ghost",
            controlSize = "sm", onClick = function() openTarget("folder", item.id) end}))
    end
    if #actions > 0 then table.insert(content, ui.row({gap = 6, align = "center"}, actions)) end
    return card(item.id, content)
end

local function render(brief)
    if not visible then return end
    local agenda = brief and brief.agenda
    local header = {
        ui.label({text = "Weekly agenda", fontSize = 16, fontWeight = "semibold", color = "primary", flexGrow = 1}),
        ui.button({glyph = "archive", variant = "primary", width = 32, height = 32, tooltip = "Open archive",
                   onClick = function() openTarget("archive") end, enabled = agenda ~= nil}),
        ui.button({glyph = "x", variant = "outline", width = 32, height = 32, tooltip = "Close agenda",
                   onClick = function() panel.close() end}),
    }
    local content = {ui.row({gap = 8, align = "center"}, header)}
    if not agenda then
        local message = brief and brief.class == "error" and "Could not read the local agenda."
                        or "Reading your local agenda…"
        table.insert(content, ui.label({text = message, color = "on_surface_variant", fontSize = 14}))
        panel.render(ui.column({gap = 14}, content))
        return
    end

    if agenda.needs_login then
        table.insert(content, ui.label({text = "Sign in before the next sync. Run ~/.local/bin/dogear-desktop moodle login in a terminal.",
                                       color = "error", fontSize = 13, maxLines = 3}))
    end
    local range = ui.label({text = agenda.range, fontSize = 15, color = "secondary"})
    if #agenda.items == 0 then
        table.insert(content, card("week", {range,
            ui.label({text = "Nothing due this week", fontSize = 14, color = "on_surface_variant"})}))
        if agenda.next_due then table.insert(content, assignment(agenda.next_due, true)) end
    else
        table.insert(content, range)
        local cards = {}
        for _, item in ipairs(agenda.items) do table.insert(cards, assignment(item)) end
        table.insert(content, ui.scroll({key = "deadlines", flexGrow = 1, gap = 8}, cards))
    end
    if agenda.last_sync then
        table.insert(content, ui.label({text = "Synced " .. agenda.last_sync, fontSize = 12,
                                      color = "on_surface_variant"}))
    end
    panel.render(ui.column({gap = 12}, content))
end

function onOpen()
    visible = true
    render(noctalia.state.get("brief"))
end

function onClose()
    visible = false
end

noctalia.state.watch("brief", render)
