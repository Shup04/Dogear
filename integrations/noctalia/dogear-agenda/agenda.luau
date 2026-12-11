local function render(brief)
    if brief then
        barWidget.setText(brief.text)
        barWidget.setTooltip(brief.tooltip)
        barWidget.setGlyphColor(brief.class == "error" and "error" or "on_surface")
    else
        barWidget.setText("Dogear")
        barWidget.setTooltip("Reading your local agenda…")
    end
end

barWidget.setGlyph("calendar-week")
noctalia.state.watch("brief", render)
render(noctalia.state.get("brief"))

function onClick()
    noctalia.runAsync({noctalia.expandPath("~/.local/bin/dogear-desktop"), "panel"})
end
