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

local function directoryButtons(id)
    local name = id and "assignment folder" or "archive"
    return {
        ui.button({text = "File manager", glyph = "folder", variant = "ghost", controlSize = "sm",
            tooltip = "Open " .. name .. " in the file manager",
            onClick = function() openTarget(id and "folder" or "archive", id) end}),
        ui.button({text = "Kitty", glyph = "terminal", variant = "ghost", controlSize = "sm",
            tooltip = "Open " .. name .. " in a Kitty terminal",
            onClick = function() openTarget("terminal", id) end}),
    }
end

local function assignment(item, nextUp)
    local content = {}
    if nextUp then
        table.insert(content, ui.label({text = "Next deadline", fontSize = 13, color = "secondary"}))
    end
    table.insert(content, ui.label({text = item.title, fontSize = 15, fontWeight = "semibold", maxLines = 3}))
    table.insert(content, ui.label({text = item.course .. " · " .. item.when, fontSize = 13,
                                   color = "on_surface_variant", maxLines = 2}))
    local actions = item.has_folder and directoryButtons(item.id) or {}
    if item.has_url then
        table.insert(actions, 1, ui.button({text = "Moodle", glyph = "external-link", variant = "secondary",
            controlSize = "sm", onClick = function() openTarget("moodle", item.id) end}))
    end
    if #actions > 0 then table.insert(content, ui.row({gap = 6, align = "center"}, actions)) end
    return card(item.id, content)
end

local function render(brief)
    if not visible then return end
    local agenda = brief and brief.agenda
    local title = {ui.label({text = "Weekly agenda", fontSize = 16, fontWeight = "semibold", color = "primary"})}
    if agenda and agenda.last_sync then
        table.insert(title, ui.label({text = "Synced " .. agenda.last_sync, fontSize = 12,
                                     color = "on_surface_variant"}))
    end
    local header = {
        ui.column({gap = 2, flexGrow = 1}, title),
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

    local archive = directoryButtons()
    table.insert(archive, 1, ui.label({text = "Archive", fontSize = 14, flexGrow = 1}))
    table.insert(content, ui.row({gap = 6, align = "center"}, archive))
    local deadlines = {}
    if agenda.needs_login then
        table.insert(deadlines, ui.label({text = "Sign in before the next sync. Run ~/.local/bin/dogear-desktop moodle login in a terminal.",
                                         color = "error", fontSize = 13, maxLines = 3}))
    end
    local overdue = agenda.overdue or {}
    if #overdue > 0 then
        table.insert(deadlines, ui.label({text = "Overdue (" .. #overdue .. ")", fontSize = 15,
                                         fontWeight = "semibold", color = "error"}))
        for _, item in ipairs(overdue) do table.insert(deadlines, assignment(item)) end
    end
    local range = ui.label({text = "This week · " .. agenda.range, fontSize = 15, color = "secondary"})
    if #agenda.items == 0 then
        table.insert(deadlines, card("week", {range,
            ui.label({text = #overdue > 0 and "Nothing upcoming this week" or "Nothing due this week",
                      fontSize = 14, color = "on_surface_variant"})}))
        if agenda.next_due then table.insert(deadlines, assignment(agenda.next_due, true)) end
    else
        table.insert(deadlines, range)
        for _, item in ipairs(agenda.items) do table.insert(deadlines, assignment(item)) end
    end
    -- A content-sized panel measures an unconstrained scroll at its full list height.
    local count = #overdue + #agenda.items + (agenda.next_due and 1 or 0)
    if count > 1 or (count > 0 and agenda.needs_login) then
        table.insert(content, ui.scroll({key = "deadlines", height = 408, gap = 8}, deadlines))
    else
        table.insert(content, ui.column({gap = 8}, deadlines))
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
