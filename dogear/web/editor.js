import { Marked } from "marked";
import DOMPurify from "dompurify";
import katex from "katex";
import hljs from "highlight.js/lib/common";
import {
    createElement, Bold, BookOpen, Check, Code, Columns2, Heading, ImagePlus, Italic,
    Link, List, ListChecks, ListOrdered, Lock, Printer, Quote, Save, Sigma, Table2,
} from "lucide";

const node = (tag, className = "", text = "") => {
    const el = document.createElement(tag);
    el.className = className;
    el.textContent = text;
    return el;
};
const icon = shape => createElement(shape, {width: 16, height: 16, "aria-hidden": true});
const escape = text => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;");
const label = text => text.replace(/[\\[\]*_`~]/g, "\\$&").replace(/\s+/g, " ");
let pickerCount = 0;

// Tokenize before Markdown can consume the backslashes in TeX. Code spans and
// fenced blocks retain their own syntax. Render into the cleaned fragment.
const markdown = new Marked({
    gfm: true,
    extensions: [{
        name: "formula",
        level: "inline",
        start: src => src.indexOf("$"),
        tokenizer(src) {
            const match = /^\$\$([\s\S]+?)\$\$|^\$(?!\s)((?:\\.|[^$\\\n])+?)\$(?!\d)/.exec(src);
            if (match) return {type: "formula", raw: match[0], text: match[1] ?? match[2], block: !!match[1]};
        },
        renderer(token) {
            return `<span class="math-${token.block ? "display" : "inline"}">${escape(token.text)}</span>`;
        },
    }],
    renderer: {
        html: token => escape(token.text),
        // No src until the caller has verified the workspace asset.
        image: token => `<img data-file="${escape(token.href)}" alt="${escape(token.text)}">`,
    },
});

function transcript(text) {
    const body = node("div", "de-transcript");
    const stamp = /^(\s*\[?)((?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d+)?)(?=\]|\s|$)/gm;
    let offset = 0;
    for (const match of text.matchAll(stamp)) {
        const at = node("a", "de-time", match[2]);
        at.href = "#audio-time=" + match[2];
        body.append(text.slice(offset, match.index) + match[1], at);
        offset = match.index + match[0].length;
    }
    body.append(text.slice(offset));
    return body;
}

export function preview(text, asset) {
    const fragment = DOMPurify.sanitize(markdown.parse(text), {
        RETURN_DOM_FRAGMENT: true,
        ALLOWED_TAGS: "a blockquote br code del em h1 h2 h3 h4 h5 h6 hr img input li ol p pre span strong table tbody td th thead tr ul".split(" "),
        ALLOWED_ATTR: ["align", "alt", "checked", "class", "disabled", "href", "start", "title", "type", "data-file"],
        ALLOW_DATA_ATTR: false,
    });
    for (const el of fragment.querySelectorAll("span.math-inline,span.math-display")) {
        katex.render(el.textContent, el, {
            displayMode: el.classList.contains("math-display"), trust: false, maxSize: 15,
            maxExpand: 500, throwOnError: false, errorColor: "#ff994f",
        });
    }
    for (const code of fragment.querySelectorAll("pre > code[class]")) {
        if (hljs.getLanguage(code.className.slice("language-".length))) hljs.highlightElement(code);
    }
    for (const img of fragment.querySelectorAll("img")) {
        let src;
        try { src = asset(decodeURIComponent(img.dataset.file)); } catch { /* broken image */ }
        if (src) img.src = src;
        else img.replaceWith(node("em", "de-missing", img.alt || "Image unavailable"));
    }
    for (const link of fragment.querySelectorAll("a")) {
        const href = link.getAttribute("href") || "";
        if (/^#audio-time=(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d+)?$/.test(href)) {
            link.className = "de-time";
        } else if (href.startsWith("#dogear=")) {
            link.className = "de-citation";
        } else if (/^https?:\/\//i.test(href)) {
            link.target = "_blank";
            link.rel = "noreferrer noopener";
        } else {
            link.removeAttribute("href");
        }
    }
    return fragment;
}

// Textareas normalize CR and CRLF to LF. Keep the original separators, including
// those on unchanged trailing lines when the user inserts or removes a paragraph.
function sourceText(value, original) {
    if (!original.includes("\r")) return value;
    const ends = original.match(/\r\n?|\n/g);
    if (ends.every(end => end === ends[0])) return value.replaceAll("\n", ends[0]);
    const before = original.split(/\r\n?|\n/);
    const after = value.split("\n");
    let suffix = 0;
    while (suffix < Math.min(before.length, after.length)
        && before.at(-suffix - 1) === after.at(-suffix - 1)) suffix++;
    let i = 0;
    return value.replaceAll("\n", () => {
        const offset = i >= after.length - suffix - 1 ? before.length - after.length : 0;
        return ends[i++ + offset] || ends[0];
    });
}

export function mountEditor(container, {
    text, version, writable, path, save, reload, upload, citations, openCitation, playAt, onStatus, asset, notify,
}) {
    const shell = node("div", "de");
    const toolbar = node("div", "de-bar");
    const modes = node("div", "de-modes");
    const controls = node("div", "de-buttons");
    const trouble = node("div", "de-error");
    const panes = node("div", "de-panes");
    const writing = node("div", "de-writing");
    const input = node("textarea", "de-input");
    const picker = node("div", "de-picker");
    const article = node("article", "de-article");
    const footer = node("div", "de-footer");
    const status = node("button", "de-status");
    const words = node("span");
    const position = node("span");
    picker.hidden = trouble.hidden = true;
    picker.id = "de-sources-" + ++pickerCount;
    picker.role = "listbox";
    picker.setAttribute("aria-label", "Citation suggestions");
    if (writable) {
        input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-controls", picker.id);
    }
    trouble.role = "alert";
    article.setAttribute("aria-label", "Document preview");
    writing.append(input, picker);
    Object.assign(input, {readOnly: !writable, placeholder: "Write in Markdown, or type [[ to cite a source…"});
    input.setAttribute("aria-label", path.split("/").pop());
    input.value = text;
    article.tabIndex = 0;
    toolbar.append(modes, controls);
    panes.append(writing, article);
    footer.append(status, words, position);
    shell.append(toolbar, trouble, panes, footer);
    container.append(shell);

    let saved = input.value;
    let destroyed = false;
    let mode, rendered, saveTask, saveTimer, renderTimer, countTimer;
    const pending = new Set();
    const dirty = () => !!saveTask || pending.size > 0 || input.value !== saved;

    function button(parent, name, shape, action) {
        const btn = node("button", "", shape ? "" : name);
        btn.type = "button";
        btn.title = name;
        btn.setAttribute("aria-label", name);
        if (shape) btn.append(icon(shape));
        btn.onclick = action;
        parent.append(btn);
        return btn;
    }

    function update(message) {
        if (destroyed) return;
        status.replaceChildren(icon(!writable ? Lock : message === "Saved" ? Check : Save), message);
        status.title = writable ? "Save now (Ctrl+S)" : "Read-only source";
        status.disabled = !writable;
        onStatus(message);
    }

    function download() {
        const link = node("a");
        link.download = path.split("/").pop();
        link.href = URL.createObjectURL(new Blob([sourceText(input.value, text)], {type: "text/plain"}));
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    }

    async function loadFromDisk() {
        if (!confirm("Replace this draft with the current file from disk? Unsaved changes will be lost.")) return;
        const draft = input.value, expected = version;
        try {
            const file = await reload();
            if (destroyed) return;
            if (draft !== input.value || pending.size || saveTask || version !== expected)
                return notify("The draft changed while reloading. Try again.");
            version = file.version;
            input.value = text = file.text;
            saved = input.value;
            trouble.hidden = true;
            count();
            if (!article.hidden) render();
            update("Saved");
        } catch (error) {
            notify(error.message || "Could not reopen the file. Your draft is still available.");
        }
    }

    async function flush() {
        clearTimeout(saveTimer);
        if (pending.size) await Promise.all([...pending]);
        if (saveTask) return saveTask;
        if (destroyed || !writable || saved === input.value) return;
        // Serialize writes. Changes typed during a save use its new version.
        async function drain() {
            while (saved !== input.value) {
                const value = input.value;
                update("Saving…");
                const source = sourceText(value, text);
                const next = await save(source, version);
                version = next.version;
                text = source;
                saved = value;
            }
            trouble.hidden = true;
            update("Saved");
        }
        saveTask = drain().catch(error => {
            clearTimeout(saveTimer);
            trouble.replaceChildren(node("span", "", error.message || "Could not save this file."));
            button(trouble, "Retry", null, saveNow);
            button(trouble, "Download draft", null, download);
            if (reload) button(trouble, "Load from disk", null, loadFromDisk);
            trouble.hidden = false;
            update("Save failed");
            throw error;
        }).finally(() => { saveTask = null; });
        return saveTask;
    }

    function saveNow() { flush().catch(() => {}); }
    status.onclick = saveNow;
    function hidden() {
        if (document.hidden && dirty() && trouble.hidden) saveNow();
    }
    document.addEventListener("visibilitychange", hidden);
    shell.addEventListener("keydown", event => {
        if (event.defaultPrevented || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
        const key = event.key.toLowerCase();
        if (key === "p" || key === "s") {
            event.preventDefault();
            if (key === "p") exportPdf();
            else saveNow();
        }
    });
    function render() {
        if (rendered === input.value) return;
        try {
            const raw = !writable && /\.(?:txt|vtt|srt)$/i.test(path);
            article.replaceChildren(raw ? transcript(input.value) : preview(input.value, asset));
            for (const time of article.querySelectorAll(".de-time")) {
                time.title = playAt ? "Play recording at this time" : "Show transcript line";
            }
            if (!article.textContent.trim() && !article.childElementCount)
                article.append(node("em", "de-missing", "This document is empty."));
            rendered = input.value;
        } catch {
            article.replaceChildren(node("pre", "", input.value));
            notify("Preview unavailable. Showing the source text.");
        }
    }
    article.onclick = event => {
        const time = event.target.closest(".de-time");
        if (time) {
            event.preventDefault();
            const stamp = time.hash.slice("#audio-time=".length);
            return playAt ? playAt(stamp) : goTo(stamp);
        }
        const link = event.target.closest(".de-citation");
        if (!link) return;
        event.preventDefault();
        const params = new URLSearchParams(link.hash.slice(1));
        openCitation({id: params.get("dogear"), location: params.get("at"), path: params.get("path")});
    };

    async function exportPdf() {
        render();
        const page = article.cloneNode(true);
        page.classList.add("de-print");
        page.hidden = false;
        document.body.append(page);
        const cleanup = () => page.remove();
        try {
            await Promise.all([...page.querySelectorAll("img")].map(img => img.decode().catch(() => {})));
            await document.fonts.ready;
            window.addEventListener("afterprint", cleanup, {once: true});
            window.print();
        } catch {
            cleanup();
            notify("Your browser could not open the print dialog.");
        }
    }

    const writingMode = button(modes, writable ? "Write" : "Source", null, () => setMode("write"));
    const previewMode = button(modes, "Preview", null, () => setMode("preview"));
    const splitMode = button(modes, "Split view", Columns2, () => setMode("split"));
    const cite = button(toolbar, "Cite a source ([[)", BookOpen, () => insert("[["));
    cite.className = "de-cite";
    button(toolbar, "Print or save as PDF", Printer, exportPdf);

    function setMode(value) {
        mode = shell.dataset.mode = value;
        for (const [btn, key] of [[writingMode, "write"], [previewMode, "preview"], [splitMode, "split"]])
            btn.setAttribute("aria-pressed", String(mode === key));
        writing.hidden = position.hidden = mode === "preview";
        article.hidden = mode === "write";
        controls.hidden = !writable || writing.hidden;
        cite.hidden = !writable || !writing.hidden;
        if (!article.hidden) render();
        if (!writing.hidden) input.focus({preventScroll: true});
    }

    function cursor() {
        const upTo = input.value.slice(0, input.selectionStart);
        let index = -1, line = 1;
        while ((index = upTo.indexOf("\n", index + 1)) !== -1) line++;
        position.textContent = `Ln ${line}, Col ${upTo.length - upTo.lastIndexOf("\n")}`;
    }
    // Account for wrapping when revealing a transcript line or placing the picker.
    function lineTop(index) {
        const mirror = node("div", "de-input", input.value.slice(0, index));
        const caret = node("span", "", "|");
        mirror.style.cssText = "position:absolute;visibility:hidden;white-space:pre-wrap;";
        mirror.style.width = input.clientWidth + "px";
        mirror.append(caret);
        writing.append(mirror);
        const top = caret.offsetTop;
        mirror.remove();
        return top;
    }
    function count() {
        const n = input.value.match(/\S+/g)?.length || 0;
        words.textContent = `${n.toLocaleString()} ${n === 1 ? "word" : "words"}`;
        cursor();
    }

    function changed() {
        clearTimeout(countTimer);
        if (input.value.length > 64000) countTimer = setTimeout(count, 300);
        else count();
        clearTimeout(renderTimer);
        if (mode === "split") renderTimer = setTimeout(render, 125);
        clearTimeout(saveTimer);
        if (!dirty()) {
            trouble.hidden = true;
            update("Saved");
        } else if (trouble.hidden) {
            update("Unsaved changes");
            saveTimer = setTimeout(saveNow, 750);
        }
        suggest();
    }

    // Use the browser's own edit transaction so Ctrl+Z also undoes toolbar edits.
    function insert(value, start = input.selectionStart, end = input.selectionEnd, focus = true) {
        if (writing.hidden && focus) setMode("write");
        if (focus) input.focus({preventScroll: true});
        input.setSelectionRange(start, end);
        // An image upload may finish after a different file has taken focus.
        if (document.activeElement !== input || !document.execCommand("insertText", false, value)) {
            input.setRangeText(value, start, end, "end");
            changed();
        }
    }
    function surround(prefix, example, suffix = prefix) {
        const {selectionStart: start, selectionEnd: end, value} = input;
        const selection = value.slice(start, end) || example;
        if (start < end && value.slice(0, start).endsWith(prefix) && value.slice(end).startsWith(suffix)) {
            insert(selection, start - prefix.length, end + suffix.length);
            input.setSelectionRange(start - prefix.length, end - prefix.length);
            return;
        }
        insert(prefix + selection + suffix);
        input.setSelectionRange(start + prefix.length, start + prefix.length + selection.length);
    }
    function prefix(mark) {
        const start = input.value.lastIndexOf("\n", input.selectionStart - 1) + 1;
        const end = input.selectionEnd;
        const lines = input.value.slice(start, end).split("\n");
        insert(lines.map((s, i) => (mark || `${i + 1}. `) + s).join("\n"), start, end);
    }

    const file = node("input");
    Object.assign(file, {type: "file", accept: "image/png,image/jpeg,image/webp,image/gif", hidden: true});
    shell.append(file);
    function attach(image) {
        if (!image || !writable) return;
        if (!/^image\/(png|jpeg|gif|webp)$/.test(image.type)) {
            notify("Choose a PNG, JPEG, GIF or WebP image.");
            return;
        }
        update("Adding image…");
        const {value, selectionStart, selectionEnd} = input;
        const task = upload(image).then(relative => {
            if (destroyed) return;
            const src = relative.split("/").map(encodeURIComponent).join("/").replaceAll("(", "%28").replaceAll(")", "%29");
            // Never replace a new selection made while the upload was in flight.
            const [start, end] = value === input.value ? [selectionStart, selectionEnd] : [input.selectionEnd, input.selectionEnd];
            insert(`![${label(image.name)}](${src})`, start, end, false);
            if (mode === "preview") render();
        }).catch(error => {
            notify(error.message || "Could not add this image.");
            update(saved === input.value ? "Saved" : "Unsaved changes");
        }).finally(() => pending.delete(task));
        pending.add(task);
    }
    file.onchange = () => { attach(file.files[0]); file.value = ""; };
    input.onpaste = event => {
        if (writable && event.clipboardData.files.length) {
            event.preventDefault();
            attach(event.clipboardData.files[0]);
        }
    };
    writing.ondragover = event => {
        if (!writable || !event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        event.stopPropagation();
        writing.classList.add("de-over");
    };
    writing.ondragleave = () => writing.classList.remove("de-over");
    writing.ondrop = event => {
        writing.classList.remove("de-over");
        if (!writable || !event.dataTransfer.files.length) return;
        event.preventDefault();
        event.stopPropagation();
        attach(event.dataTransfer.files[0]);
    };

    const bold = () => surround("**", "bold text");
    const italic = () => surround("*", "italic text");
    const link = () => surround("[", "link text", "](https://)");
    const actions = [
        ["Heading", Heading, () => prefix("## ")],
        ["Bold (Ctrl+B)", Bold, bold],
        ["Italic (Ctrl+I)", Italic, italic],
        ["Quote", Quote, () => prefix("> ")],
        ["Code", Code, () => surround("`", "code")],
        ["Link (Ctrl+K)", Link, link],
        ["Ordered list", ListOrdered, () => prefix()],
        ["Bullet list", List, () => prefix("- ")],
        ["Task list", ListChecks, () => prefix("- [ ] ")],
        ["Table", Table2, () => insert("\n\n| Name | Value |\n| --- | --- |\n|  |  |\n\n")],
        ["Equation", Sigma, () => surround("$$\n", "x = y", "\n$$")],
        ["Add image", ImagePlus, () => file.click()],
        ["Cite a source ([[)", BookOpen, () => insert("[[")],
    ];
    for (const action of actions) button(controls, ...action);

    let generation = 0, selected = 0, choices = [], queryStart, lookup;
    function dismiss() {
        generation++;
        clearTimeout(lookup);
        picker.hidden = true;
        input.removeAttribute("aria-activedescendant");
        choices = [];
    }
    function insertCitation(citation) {
        if (!writable) return;
        const start = picker.hidden ? input.selectionStart : queryStart;
        dismiss();
        const params = new URLSearchParams({dogear: citation.id});
        if (citation.location) params.set("at", citation.location);
        if (citation.path) params.set("path", citation.path);
        const title = label([citation.title, citation.location].filter(Boolean).join(" · "));
        insert(`[${title}](#${params})`, start);
    }
    function highlight(index) {
        selected = index;
        [...picker.children].forEach((el, i) => el.setAttribute("aria-selected", String(i === selected)));
        if (choices.length) input.setAttribute("aria-activedescendant", picker.children[selected].id);
        picker.children[selected]?.scrollIntoView({block: "nearest"});
    }
    function suggest() {
        dismiss();
        const {selectionStart: end, selectionEnd, value} = input;
        if (end !== selectionEnd) return;
        const match = /\[\[([^\[\]\n]{0,120})$/.exec(value.slice(Math.max(0, end - 122), end));
        if (!match) return;
        const ticket = generation;
        queryStart = end - match[0].length;
        picker.hidden = false;
        picker.classList.toggle("de-above", lineTop(end) - input.scrollTop > input.clientHeight / 2);
        picker.replaceChildren(node("span", "", "Finding sources…"));
        lookup = setTimeout(async () => {
            try {
                const results = await citations(match[1]);
                if (ticket !== generation) return;
                choices = results.slice(0, 12);
                picker.replaceChildren();
                if (!choices.length) picker.append(node("span", "", "No matching sources."));
                for (const citation of choices) {
                    const row = button(picker, citation.title, null, () => insertCitation(citation));
                    row.id = picker.id + "-" + picker.childElementCount;
                    row.tabIndex = -1;
                    row.role = "option";
                    row.setAttribute("aria-label", [citation.title, citation.location].filter(Boolean).join(", "));
                    row.replaceChildren(node("strong", "", citation.title), node("span", "", citation.location || ""));
                    if (citation.text) row.append(node("small", "", citation.text));
                    row.onmousedown = event => event.preventDefault();
                }
                highlight(0);
            } catch {
                if (ticket === generation) picker.replaceChildren(node("span", "", "Could not load sources."));
            }
        }, 100);
    }
    input.onkeydown = event => {
        if (event.isComposing) return;
        if (!picker.hidden) {
            const n = choices.length;
            if (n && !event.shiftKey && ["ArrowDown", "ArrowUp", "Enter", "Tab"].includes(event.key)) {
                event.preventDefault();
                if (event.key === "Enter" || event.key === "Tab") insertCitation(choices[selected]);
                else highlight((selected + (event.key === "ArrowDown" ? 1 : -1) + n) % n);
                return;
            }
            if (event.key === "Escape") event.preventDefault();
            if (["Escape", "ArrowLeft", "ArrowRight", "Home", "End", "Enter"].includes(event.key)) dismiss();
        }
        if (!writable || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
        const action = {b: bold, i: italic, k: link}[event.key.toLowerCase()];
        if (action) {
            event.preventDefault();
            action();
        }
    };
    input.oninput = changed;
    input.onselectionchange = cursor;
    input.onclick = dismiss;
    input.onblur = () => {
        dismiss();
        if (dirty() && trouble.hidden) saveNow();
    };
    function goTo(location) {
        const line = /\bline (\d+)/i.exec(location);
        const time = /\b(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d+)?\b/.exec(location);
        if (!line && !time) return;
        const lines = input.value.split("\n");
        const index = line ? Number(line[1]) - 1 : lines.findIndex(s => s.includes(time[0]));
        if (index < 0 || index >= lines.length) return;
        if (writing.hidden) setMode("write");
        const start = lines.slice(0, index).join("\n").length + (index ? 1 : 0);
        input.focus();
        input.setSelectionRange(start, start + lines[index].length);
        input.scrollTop = lineTop(start) - input.clientHeight / 3;
    }

    setMode(writable ? "write" : "preview");
    update(writable ? "Saved" : "Read only");
    count();
    return {
        flush, dirty, goTo, insertCitation, exportPdf,
        focus: () => (writing.hidden ? article : input).focus({preventScroll: true}),
        destroy() {
            destroyed = true;
            document.removeEventListener("visibilitychange", hidden);
            dismiss();
            clearTimeout(saveTimer);
            clearTimeout(renderTimer);
            clearTimeout(countTimer);
            shell.remove();
        },
    };
}
