local command = {noctalia.expandPath("~/.local/bin/dogear-desktop"), "widget", "--panel-data"}
local unavailable = {
    text = "Dogear unavailable",
    tooltip = "Couldn't read the local agenda. Click to open Dogear.",
    class = "error",
}
local reading = false

-- A single reader serves the widget on every monitor.
function update()
    if reading then return end
    reading = true
    local started = noctalia.runAsync(command, function(result)
        reading = false
        local brief = noctalia.json.decode(result.stdout)
        if type(brief) == "table" and type(brief.text) == "string" and type(brief.tooltip) == "string" then
            noctalia.state.set("brief", brief)
        else
            noctalia.state.set("brief", unavailable)
        end
    end)
    if not started then
        reading = false
        noctalia.state.set("brief", unavailable)
    end
end

noctalia.setUpdateInterval(60000)
update()
