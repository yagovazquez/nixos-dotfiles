-- The clickable subtitles. Python (session.py) has already looked up every
-- word; this only draws, and calls `german _save ...` when you keep one.
local mp = require "mp"
local utils = require "mp.utils"

local opts = { session = "", command = "german", spent = "" }
require("mp.options").read_options(opts, "german")

local file = assert(io.open(opts.session, "r"))
local S = utils.parse_json(file:read("*a"))
file:close()

-- Where Easy German burns in its own subtitles, as a share of the picture.
local BAND_TOP, BAND_BOTTOM = 0.75, 0.94
local MODES = { "german", "original", "hidden" }
local MODE_NAMES = {
    german = "German only", original = "The video's own subtitles, with English", hidden = "No subtitles: just listen",
}
local GENDERS = { der = "blue", die = "red", das = "green" }

local mode, line, selected, choice = 1, 0, nil, 1
local stop_at, message, help, watched = nil, nil, false, false
local boxes = {} -- where each word was drawn, for the mouse
local overlay = mp.create_osd_overlay("ass-events")
local ruler = mp.create_osd_overlay("ass-events")
ruler.compute_bounds, ruler.hidden = true, true
local widths = {}
local marked = {} -- words marked as known in this session, so k can undo it

local function ass_color(name)
    local r, g, b = S.colors[name]:match("#(%x%x)(%x%x)(%x%x)")
    return "&H" .. b .. g .. r .. "&"
end

local function escape(text)
    return (text:gsub("\\", "\\\226\129\160"):gsub("{", "\\{"):gsub("%s", "\\h")) -- \h: spaces that aren't trimmed
end

local function screen()
    local d = mp.get_property_native("osd-dimensions")
    if not d or d.w == 0 or d.h == 0 then return nil end
    return { w = d.w, h = d.h, x = d.ml, y = d.mt, vw = d.w - d.ml - d.mr, vh = d.h - d.mt - d.mb }
end

local function measure(text, size)
    local id = size .. "|" .. text
    if not widths[id] then
        -- Between two letters, so the spaces at the ends count too.
        local function bounds(t)
            ruler.data = string.format("{\\an7\\pos(0,0)\\bord0\\shad0\\fs%d}%s", size, escape(t))
            local r = ruler:update()
            return r and r.x1 and (r.x1 - r.x0) or 0
        end
        local edges = "|nn|" .. size
        widths[edges] = widths[edges] or bounds("nn")
        widths[id] = bounds("n" .. text .. "n") - widths[edges]
    end
    return widths[id]
end

local function box(out, x0, y0, x1, y1, color, alpha)
    out[#out + 1] = string.format(
        "{\\an7\\pos(0,0)\\bord0\\shad0\\1c%s\\1a&H%s&\\p1}m %d %d l %d %d %d %d %d %d{\\p0}",
        ass_color(color), alpha or "00", x0, y0, x1, y0, x1, y1, x0, y1)
end

local function text_at(out, x, y, text, size, color)
    out[#out + 1] = string.format("{\\an4\\pos(%d,%d)\\bord0\\shad0\\q2\\fs%d\\1c%s}%s", x, y, size, ass_color(color), escape(text))
end

local function words_of(l)
    local info, result = S.lines[l], {}
    for i = 1, info.count do
        result[i] = S.sentences[info.sentence + 1].words[info.first + i]
    end
    return result
end

-- Every meaning of a word: { entry number, gloss number }
local function meanings(word)
    local result = {}
    for _, number in ipairs(word.entries) do
        for g = 1, #S.entries[number + 1].short do
            if #result < 7 then result[#result + 1] = { entry = number, gloss = g - 1 } end
        end
    end
    return result
end

local function state_of(word)
    local first = word.entries[1]
    return first and S.states[S.entries[first + 1].key] or ""
end

local function draw_popup(out, area, anchor, top, word)
    local size, small = math.floor(area.vh * 0.042), math.floor(area.vh * 0.03)
    local pad, rows = math.floor(size * 0.6), {}
    local list = meanings(word)
    if #list == 0 then
        rows[1] = { { "Not in the dictionary", small, "dim" } }
    else
        local entry = S.entries[list[choice].entry + 1]
        local title = {}
        if entry.article ~= "" then title[1] = { entry.article .. " ", size, GENDERS[entry.article] or "purple" } end
        title[#title + 1] = { entry.word, size, "fg" }
        local extra = entry.forms ~= "" and entry.forms or entry.pos
        title[#title + 1] = { "   " .. extra, small, "dim" }
        rows[1] = title
        for i, m in ipairs(list) do
            local owner = S.entries[m.entry + 1]
            local label = owner.short[m.gloss + 1]
            if owner.word ~= entry.word or owner.article ~= entry.article then
                label = (owner.article ~= "" and owner.article .. " " or "") .. owner.word .. ": " .. label
            end
            rows[#rows + 1] = { { (i == choice and "› " or "   ") .. label, small, i == choice and "yellow" or "fg" } }
        end
        local state = S.states[entry.key]
        local save = state == "saved" and "Saved ✓  Enter undo" or "Enter save"
        local note = state == "deck" and "In your Anki deck   " or state == "known" and "You know it   " or ""
        rows[#rows + 1] = { { note .. save .. ((state == "new" or state == "deck") and "  ·  k I know it" or marked[entry.key] and "  ·  k undo" or "") .. "  ·  r hear it", small, "dim" } }
    end
    local width, height = 0, pad
    for _, row in ipairs(rows) do
        row.width, row.height = 0, 0
        for _, part in ipairs(row) do
            row.width = row.width + measure(part[1], part[2])
            row.height = math.max(row.height, part[2] * 1.3)
        end
        width, height = math.max(width, row.width), height + row.height
    end
    width, height = width + 2 * pad, height + pad
    local x = math.max(area.x + pad, math.min(anchor - width / 2, area.x + area.vw - width - pad))
    local y = math.max(area.y, top - height - pad / 2)
    box(out, x, y, x + width, y + height, "bg", "08")
    y = y + pad
    for _, row in ipairs(rows) do
        local at = x + pad
        for _, part in ipairs(row) do
            text_at(out, at, y + row.height / 2, part[1], part[2], part[3])
            at = at + measure(part[1], part[2])
        end
        y = y + row.height
    end
end

local HELP = {
    "↓ or click    look up a word",
    "← →    previous / next line (or word, while looking up)",
    "↑ ↓    choose the meaning that fits",
    "Enter    save the word for Anki, or undo",
    "k    I know this word",
    "r    hear the sentence again",
    "s    subtitles: German / original with English / none",
    "Space    pause and continue",
    "q    close (it remembers where you were)",
}

-- The time you really spend: playing, or paused to look something up. A pause
-- stops counting after two minutes without touching anything.
local spent, last_tick, last_use = 0, mp.get_time(), mp.get_time()

local function draw()
    last_use = mp.get_time()
    local area, out = screen(), {}
    boxes = {}
    if not area then return end
    local current = S.lines[line]
    local visible = current and (MODES[mode] == "german" or selected)
    local top, bottom = area.y + area.vh * BAND_TOP, area.y + area.vh * BAND_BOTTOM
    if MODES[mode] ~= "original" or selected then box(out, area.x, top, area.x + area.vw, bottom, "bg") end

    if visible then
        local words, size = words_of(line), math.floor(area.vh * 0.052)
        local space, total = measure(" ", size), 0
        for _, w in ipairs(words) do total = total + measure(w.text, size) + space end
        local limit = area.vw * 0.92
        if total > limit then limit = math.max(total / math.ceil(total / limit) * 1.08, limit * 0.55) end
        local rows = { { width = 0 } }
        for i, w in ipairs(words) do
            local row, wide = rows[#rows], measure(w.text, size)
            if #row > 0 and row.width + wide > limit then
                row = { width = 0 }
                rows[#rows + 1] = row
            end
            row[#row + 1] = { i = i, word = w, x = row.width, wide = wide }
            row.width = row.width + wide + space
        end
        local height = size * 1.25
        local y = (top + bottom) / 2 - height * #rows / 2
        for _, row in ipairs(rows) do
            local left = area.x + (area.vw - row.width + space) / 2
            for _, item in ipairs(row) do
                local x, state = left + item.x, state_of(item.word)
                boxes[#boxes + 1] = { i = item.i, x0 = x - space / 2, x1 = x + item.wide + space / 2, y0 = y, y1 = y + height }
                if item.i == selected then box(out, x - space / 2, y, x + item.wide + space / 2, y + height, "selected") end
                text_at(out, x, y + height / 2, item.word.text, size,
                    state == "saved" and "cyan" or state == "new" and "yellow" or "fg")
            end
            y = y + height
        end
        if selected then
            for _, b in ipairs(boxes) do
                if b.i == selected then draw_popup(out, area, (b.x0 + b.x1) / 2, top, words[selected]) end
            end
        end
    end

    local small = math.floor(area.vh * 0.032)
    if help then
        local wide = 0
        for _, row in ipairs(HELP) do wide = math.max(wide, measure(row, small)) end
        box(out, area.x + small, area.y + small, area.x + wide + 3 * small, area.y + (2 + 1.4 * #HELP) * small, "bg", "10")
        for i, row in ipairs(HELP) do
            text_at(out, area.x + 2 * small, area.y + small * (1.2 + 1.4 * i), row, small, "fg")
        end
    elseif message then
        box(out, area.x + small, area.y + small, area.x + measure(message, small) + 3 * small, area.y + 3 * small, "bg", "10")
        text_at(out, area.x + 2 * small, area.y + 2 * small, message, small, "fg")
    end
    overlay.res_x, overlay.res_y = area.w, area.h
    overlay.data = table.concat(out, "\n")
    overlay:update()
end

local clear_message = mp.add_timeout(3, function() message = nil; draw() end)
clear_message:kill()
local function say(text)
    message = text
    clear_message:kill()
    clear_message:resume()
    draw()
end

local function line_at(time)
    local low, high = 0, #S.lines
    while low < high do
        local middle = math.ceil((low + high) / 2)
        if S.lines[middle].start <= time + 0.05 then low = middle else high = middle - 1 end
    end
    return low
end

local function go_to(l)
    line = math.max(1, math.min(l, #S.lines))
    mp.commandv("seek", S.lines[line].start, "absolute+exact")
end

local function select(i)
    if not S.lines[line] then return end
    if mp.get_property_native("pause") == false then mp.set_property_native("pause", true) end
    selected, choice, stop_at = i, 1, nil
    draw()
end

local function leave()
    selected, stop_at = nil, nil
    draw()
end

local function begin()
    if not S.lines[line] then return end
    local words = words_of(line)
    for i, w in ipairs(words) do
        if state_of(w) == "new" then return select(i) end
    end
    select(1)
end

local function current_entry()
    if not selected then return nil end
    local pick = meanings(words_of(line)[selected])[choice]
    return pick and S.entries[pick.entry + 1], pick
end

local function call(entry, ...)
    mp.command_native_async(
        { name = "subprocess", args = { opts.command, ... }, capture_stdout = true, playback_only = false },
        function(ok, result)
            local reply = ok and result.status == 0 and utils.parse_json(result.stdout or "")
            if reply and entry and reply.state ~= "" then S.states[entry.key] = reply.state end
            if entry then say(reply and reply.message or "That didn't work") end
        end)
end

local function save()
    if not selected then return begin() end
    local entry, pick = current_entry()
    if not entry or entry.busy then return end
    if S.states[entry.key] == "saved" then
        call(entry, "_unsave", entry.word)
    else
        S.states[entry.key] = "saved" -- shown at once; the reply confirms it
        call(entry, "_save", opts.session, tostring(line - 1), tostring(S.lines[line].first + selected - 1),
            tostring(pick.entry), tostring(pick.gloss))
        draw()
    end
end

local function know()
    local entry = current_entry()
    if not entry then return end
    local state = S.states[entry.key]
    if marked[entry.key] and state == "known" then
        marked[entry.key] = nil
        call(entry, "_unknow", entry.word)
    elseif state == "new" or state == "deck" then
        marked[entry.key] = true
        call(entry, "_know", entry.word)
    end
end

local function step(by)
    if not selected then return go_to(line + by) end
    local count = S.lines[line].count
    if selected + by >= 1 and selected + by <= count then return select(selected + by) end
    if not S.lines[line + by] then return end
    go_to(line + by)
    select(by > 0 and 1 or S.lines[line].count)
end

local function meaning(by)
    local count = #meanings(words_of(line)[selected])
    if count > 0 then choice = (choice - 1 + by) % count + 1 end
    draw()
end

local function hear()
    local current = S.lines[line]
    if not current then return end
    local sentence = S.sentences[current.sentence + 1]
    if selected then
        stop_at = sentence["end"] + 0.35
        mp.commandv("seek", math.max(0, sentence.start - 0.15), "absolute+exact")
        mp.set_property_native("pause", false)
    else
        mp.commandv("seek", math.max(0, sentence.start - 0.15), "absolute+exact")
    end
end

local function bind(key, name, action, repeats)
    mp.add_forced_key_binding(key, "german-" .. name, action, { repeatable = repeats or false })
end
bind("LEFT", "left", function() step(-1) end, true)
bind("RIGHT", "right", function() step(1) end, true)
bind("DOWN", "down", function() if selected then meaning(1) else begin() end end, true)
bind("UP", "up", function() if selected then meaning(-1) else hear() end end, true)
bind("ENTER", "enter", save)
bind("KP_ENTER", "kp-enter", save)
bind("k", "know", know)
bind("r", "hear", hear)
bind("?", "help", function() help = not help; draw() end)
bind("s", "subtitles", function() mode = mode % #MODES + 1; say(MODE_NAMES[MODES[mode]]) end)
bind("ESC", "escape", function()
    if help then help = false; draw()
    elseif selected then leave()
    else mp.set_property_native("fullscreen", false) end
end)
bind("SPACE", "space", function()
    if selected then
        leave()
        mp.set_property_native("pause", false)
    else
        mp.commandv("cycle", "pause")
    end
end)

-- The mouse only belongs to us while it's on a word, so mpv's own controls work.
local over = nil
mp.observe_property("mouse-pos", "native", function(_, mouse)
    local found = nil
    if mouse and mouse.hover then
        for _, b in ipairs(boxes) do
            if mouse.x >= b.x0 and mouse.x < b.x1 and mouse.y >= b.y0 and mouse.y < b.y1 then found = b.i end
        end
    end
    if found and not over then
        mp.add_forced_key_binding("MBTN_LEFT", "german-click", function()
            if over and over == selected then save() elseif over then select(over) end
        end)
        mp.add_forced_key_binding("MBTN_LEFT_DBL", "german-double", function() end)
    elseif over and not found then
        mp.remove_key_binding("german-click")
        mp.remove_key_binding("german-double")
    end
    over = found
end)

mp.observe_property("time-pos", "number", function(_, time)
    if not time then return end
    if stop_at and time >= stop_at then
        stop_at = nil
        mp.set_property_native("pause", true)
    end
    if not selected then
        local now = line_at(time)
        if now ~= line then line = now; draw() end
    end
    if not watched and S.duration and time > S.duration * 0.85 then
        watched = true
        call(nil, "_watched", opts.session)
    end
end)
mp.add_periodic_timer(1, function()
    local now = mp.get_time()
    if mp.get_property_native("pause") == false then last_use = now end
    if now - last_use < 120 then spent = spent + math.min(now - last_tick, 2) end -- 2: the laptop slept
    last_tick = now
end)
mp.register_event("shutdown", function()
    if opts.spent == "" then return end
    local before = io.open(opts.spent, "r") -- time that couldn't be logged earlier
    if before then
        local old = utils.parse_json(before:read("*a"))
        before:close()
        spent = spent + (old and tonumber(old.seconds) or 0)
    end
    local out = io.open(opts.spent, "w")
    if out then
        out:write(utils.format_json({ seconds = spent, at = os.time() }))
        out:close()
    end
end)
mp.observe_property("osd-dimensions", "native", function() widths = {}; draw() end)
mp.register_event("file-loaded", function() say("↓ look up a word  ·  s subtitles  ·  ? all keys") end)
