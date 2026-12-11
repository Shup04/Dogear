local function render(brief)
    if brief then
        barWidget.setText(brief.text)
        barWidget.setTooltip(brief.tooltip)
        local needsAttention = brief.class == "error" or brief.class == "overdue"
        barWidget.setGlyphColor(needsAttention and "error" or "on_surface")
    else
        barWidget.setText("Dogear")
        barWidget.setTooltip("Reading your local agenda…")
    end
end

barWidget.setGlyph("calendar-week")
noctalia.state.watch("brief", render)
render(noctalia.state.get("brief"))
