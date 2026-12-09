/* The post editor: Ghost's editor (Koenig) with Ghost's title, feature image,
   post settings and publish flow around it.

   Saving follows Ghost: a draft saves itself three seconds after the last
   change; a published or scheduled post changes only when Update is pressed,
   while its settings (URL, tags, excerpt…) save as soon as they change. Every
   save sends the updated_at it was made from, so a copy opened in another tab
   can't overwrite this one unseen (the server answers 409). */
import React from "react";
import {createRoot} from "react-dom/client";
import {HtmlOutputPlugin, KoenigComposer, KoenigEditor, WordCountPlugin} from "koenig";

const h = React.createElement;
const F = window.Flatout;
const root = document.getElementById("post-editor");
const $ = (id) => document.getElementById(id);
const KIND = root.dataset.type;
const SITE_URL = root.dataset.siteUrl;
const AUTOSAVE_MS = 3000;

const state = {
    post: null,               // the server's copy, as of the last save
    title: "", lexical: "", html: "",
    seq: 0, savedSeq: 0,      // edits made, and the edit the last save included
    saving: null,             // the save in flight
    queued: false,
    timer: null,
    editorAPI: null,
    words: 0,
    tags: [], authors: []     // every tag and author, for the pickers
};

// ———————————————————————————— The API ————————————————————————————

async function api(method, url, body) {
    const opts = {method, headers: {"X-CSRF": F.csrf, "Accept": "application/json"}};
    if (body !== undefined) {
        opts.headers["Content-Type"] = "application/json";
        opts.body = JSON.stringify(body);
    }
    const resp = await fetch(url, opts);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
        const err = new Error(data.error || `The server answered ${resp.status}.`);
        err.status = resp.status;
        err.errors = data.errors || [];
        throw err;
    }
    return data;
}

// ———————————————————————————— Saving ————————————————————————————

const isLive = () => state.post && (state.post.status === "published" || state.post.status === "scheduled");
const dirty = () => state.seq !== state.savedSeq;

function changed() {
    state.seq += 1;
    showState();
    clearTimeout(state.timer);
    if (!isLive()) state.timer = setTimeout(() => save({auto: true}), AUTOSAVE_MS);
}

function contentPayload() {
    return {title: state.title, lexical: state.lexical, html: state.html,
            feature_image: $("pe-feature-img").dataset.url || "",
            feature_image_alt: $("pe-feature-alt").value, feature_image_caption: $("pe-feature-caption").value};
}

// Save the post. ``fields`` alone saves just those (a setting); otherwise
// the content goes too. Saves run one at a time; one asked for meanwhile
// runs after.
async function save({auto = false, fields = null, extra = {}} = {}) {
    if (state.saving) {
        if (!fields) state.queued = true;
        await state.saving.catch(() => {});
        if (fields) return save({auto, fields, extra});
        return state.post;
    }
    const seq = state.seq;
    const body = Object.assign(fields ? {} : contentPayload(), fields || {}, extra);
    if (state.post && state.post.id) body.updated_at = state.post.updated_at;
    const run = (async () => {
        let data;
        if (!state.post || !state.post.id) {
            data = await api("POST", "/api/v1/posts", Object.assign({type: KIND}, body));
            history.replaceState(null, "", `/admin/posts/${data.post.id}`);
        } else {
            data = await api("PATCH", `/api/v1/posts/${state.post.id}${auto ? "?save=autosave" : ""}`, body);
        }
        state.post = data.post;
        if (!fields) state.savedSeq = seq;
        return data.post;
    })();
    state.saving = run;
    showState("saving");
    try {
        const post = await run;
        hideError();
        fillSettings();
        return post;
    } catch (err) {
        showError(err.status === 409 ? err.message : `Couldn't save: ${err.message}`, err.errors);
        throw err;
    } finally {
        state.saving = null;
        showState();
        if (state.queued) {
            state.queued = false;
            if (dirty() && !isLive()) save({auto: true}).catch(() => {});
        }
    }
}

function showState(mode) {
    const el = $("pe-state");
    const p = state.post;
    let text;
    if (mode === "saving") text = "Saving…";
    else if (!p || !p.id) text = dirty() ? "New" : "New";
    else if (p.status === "draft") text = dirty() ? "Draft" : "Draft · Saved";
    else if (p.status === "scheduled") text = `Scheduled · ${when(p.published_at)}`;
    else text = dirty() ? "Published · Unsaved changes" : "Published";
    el.textContent = text;
    el.dataset.status = p ? p.status : "new";
    const pub = $("pe-publish");
    const label = pub.querySelector(".btn-label");
    const unpub = $("pe-unpublish");
    if (isLive()) {
        label.textContent = "Update";
        pub.disabled = !dirty() || !!state.saving;
        unpub.hidden = false;
        unpub.textContent = p.status === "scheduled" ? "Unschedule" : "Unpublish";
    } else {
        label.textContent = "Publish";
        pub.disabled = false;
        unpub.hidden = true;
    }
}

function when(iso) {
    if (!iso) return "";
    return new Date(iso).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"});
}

function showError(message, errors) {
    const el = $("pe-error");
    const detail = (errors || []).filter((e) => e.message).map((e) => e.message).join(" ");
    el.textContent = detail && detail !== message ? `${message} ${detail}` : message;
    el.hidden = false;
}
function hideError() { $("pe-error").hidden = true; }

// ———————————————————————————— Koenig ————————————————————————————

const fileTypes = {
    image: {mimeTypes: ["image/gif", "image/jpg", "image/jpeg", "image/png", "image/svg+xml", "image/webp", "image/avif"],
            extensions: ["gif", "jpg", "jpeg", "png", "svg", "svgz", "webp", "avif"]},
    mediaThumbnail: {mimeTypes: ["image/gif", "image/jpg", "image/jpeg", "image/png", "image/webp"],
                     extensions: ["gif", "jpg", "jpeg", "png", "webp"]},
    video: {mimeTypes: ["video/mp4", "video/webm", "video/ogg"], extensions: ["mp4", "webm", "ogv"]},
    audio: {mimeTypes: ["audio/mp3", "audio/mpeg", "audio/ogg", "audio/wav", "audio/x-wav", "audio/mp4", "audio/x-m4a"],
            extensions: ["mp3", "wav", "ogg", "m4a"]},
    file: {mimeTypes: [], extensions: []}
};

async function uploadOne(file, type = "image") {
    const form = new FormData();
    form.append("file", file);
    // The file card takes any file; the rest are recognised by their content.
    const resp = await fetch(`/api/v1/media${type === "file" ? "?kind=file" : ""}`, {method: "POST", headers: {"X-CSRF": F.csrf, "Accept": "application/json"},
                                               body: form});
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || `The upload failed (${resp.status}).`);
    return data.media.url;
}

// Koenig's upload hook: a hook per file type, returning the upload state.
function useFileUpload(type = "") {
    const [progress, setProgress] = React.useState(100);
    const [isLoading, setLoading] = React.useState(false);
    const [errors, setErrors] = React.useState([]);
    const [filesNumber, setFilesNumber] = React.useState(0);

    async function upload(files = []) {
        files = Array.from(files);
        setFilesNumber(files.length);
        setLoading(true);
        setProgress(10);
        const kinds = fileTypes[type] || fileTypes.file;
        const results = [], failed = [];
        for (const file of files) {
            const ext = (file.name.split(".").pop() || "").toLowerCase();
            if (kinds.extensions.length && !kinds.extensions.includes(ext)) {
                failed.push({fileName: file.name,
                             message: `The file type you uploaded is not supported. Please use .${kinds.extensions.join(", .").toUpperCase()}`});
                continue;
            }
            try {
                results.push({url: await uploadOne(file, type), fileName: file.name});
            } catch (err) {
                failed.push({fileName: file.name, message: err.message});
            }
            setProgress(Math.round(10 + 90 * (results.length + failed.length) / files.length));
        }
        setErrors(failed);
        setLoading(false);
        setProgress(100);
        return results.length ? results : null;
    }
    return {progress, isLoading, upload, errors, filesNumber};
}

async function fetchEmbed(url, {type}) {
    return api("GET", `/api/v1/oembed?url=${encodeURIComponent(url)}&type=${encodeURIComponent(type || "embed")}`);
}

function Editor({initialLexical, initialHtml, darkMode}) {
    const [snippets, setSnippets] = React.useState([]);
    React.useEffect(() => {
        api("GET", "/api/v1/snippets").then((d) => setSnippets(d.snippets.map((s) => ({id: s.id, name: s.name, value: s.value}))))
            .catch(() => {});
    }, []);
    const createSnippet = React.useCallback(async ({name, value}) => {
        const d = await api("POST", "/api/v1/snippets", {name, value});
        setSnippets((list) => [...list.filter((s) => s.name !== name), {id: d.snippet.id, name, value}]);
    }, []);
    const deleteSnippet = React.useCallback(async (snippet) => {
        const s = snippets.find((x) => x.name === snippet.name);
        if (s && s.id) await api("DELETE", `/api/v1/snippets/${s.id}`);
        setSnippets((list) => list.filter((x) => x.name !== snippet.name));
    }, [snippets]);

    const cardConfig = React.useMemo(() => ({
        fetchEmbed,
        fetchAutocompleteLinks: async () => {
            const d = await api("GET", "/api/v1/posts/links");
            const items = (d.groups[0] || {items: []}).items.map((i) => ({label: i.title, value: SITE_URL + i.url}));
            return [{label: "Homepage", value: SITE_URL + "/"}, ...items];
        },
        searchLinks: async (term) => {
            const d = await api("GET", `/api/v1/posts/links?q=${encodeURIComponent(term || "")}`);
            return d.groups.map((g) => ({...g, items: g.items.map((i) => ({...i, url: SITE_URL + i.url}))}));
        },
        siteUrl: SITE_URL,
        siteTitle: root.dataset.siteTitle,
        membersEnabled: false,
        stripeEnabled: false,
        feature: {transistor: false},
        snippets, createSnippet, deleteSnippet
    }), [snippets, createSnippet, deleteSnippet]);

    const onChange = React.useCallback((json) => {
        const text = JSON.stringify(json);
        if (text === state.lexical) return;
        const first = !state.lexical;
        state.lexical = text;
        // Opening a post fires a change with what was loaded: not an edit.
        if (first && state.loadedFromLexical) return;
        changed();
    }, []);
    // The HTML catches up with an edit inside a card (a callout's text, a
    // caption) only when the card is left, after the JSON did: a new HTML is
    // an edit of its own, once the writer has started editing.
    const setHtml = React.useCallback((html) => {
        const clean = cleanHtml(html);
        if (clean === state.html) return;
        state.html = clean;
        if (state.seq > 0) changed();
    }, []);

    return h(KoenigComposer, {
        cardConfig, darkMode, fileUploader: {useFileUpload, fileTypes},
        initialEditorState: initialLexical || undefined, isTKEnabled: true
    }, h(KoenigEditor, {
        cursorDidExitAtTop: () => $("pe-title").focus(),
        darkMode,
        onChange,
        registerAPI: (api) => { state.editorAPI = api; }
    }, h(WordCountPlugin, {onChange: (n) => { state.words = n; showWords(); }}),
       h(HtmlOutputPlugin, {html: initialHtml || "", setHtml})));
}

// The editor's HTML as Ghost's own renderer writes it: no direction or
// white-space attributes, no <b> around <strong> or <i> around <em>, no
// editor classes, a bare <hr>, ids on headings, and no empty last paragraph.
function cleanHtml(html) {
    if (!html) return "";
    const doc = document.createElement("template");
    doc.innerHTML = html;
    const box = doc.content;
    box.querySelectorAll("[dir]").forEach((el) => el.removeAttribute("dir"));
    box.querySelectorAll("li[value]").forEach((el) => el.removeAttribute("value"));
    box.querySelectorAll("[spellcheck]").forEach((el) => el.removeAttribute("spellcheck"));
    box.querySelectorAll('[style="white-space: pre-wrap;"]').forEach((el) => el.removeAttribute("style"));
    box.querySelectorAll("strong, em, s, u, code, sub, sup, mark").forEach((el) => {
        if (/^(bold|italic|strikethrough|underline|code|subscript|superscript|highlight)(\s|$)/.test(el.className)) {
            el.removeAttribute("class");
        }
    });
    const unwrap = (el) => { el.replaceWith(...el.childNodes); };
    box.querySelectorAll("b > strong:only-child").forEach((el) => unwrap(el.parentElement));
    box.querySelectorAll("i > em:only-child").forEach((el) => unwrap(el.parentElement));
    box.querySelectorAll("span").forEach((el) => { if (!el.attributes.length) unwrap(el); });
    box.querySelectorAll("div > hr:only-child").forEach((hr) => {
        const div = hr.parentElement;
        if (!div.attributes.length) div.replaceWith(hr);
    });
    const ids = new Set();
    box.querySelectorAll("h1, h2, h3, h4, h5, h6").forEach((el) => {
        if (el.closest(".kg-card") || el.id) return;
        let id = el.textContent.toLowerCase().trim().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "") || "section";
        let n = 2, base = id;
        while (ids.has(id)) id = `${base}-${n++}`;
        ids.add(id);
        el.id = id;
    });
    while (box.lastChild && box.lastChild.nodeName === "P" && !box.lastChild.textContent.trim()
           && !box.lastChild.querySelector("img")) {
        box.lastChild.remove();
    }
    box.normalize();
    return doc.innerHTML;
}

function showWords() {
    $("pe-words").textContent = `${state.words} word${state.words === 1 ? "" : "s"}`;
}

// Clicking under the content puts the cursor at its end, as Ghost does.
$("pe-scroll").addEventListener("mousedown", (e) => {
    if (!state.editorAPI || e.target.closest(".pe-canvas > *")) return;
    const ed = state.editorAPI.editorInstance;
    const rootEl = ed && ed.getRootElement();
    if (rootEl && e.clientY > rootEl.getBoundingClientRect().bottom) {
        e.preventDefault();
        if (state.editorAPI.lastNodeIsDecorator && state.editorAPI.lastNodeIsDecorator()) {
            state.editorAPI.insertParagraphAtBottom();
        }
        state.editorAPI.focusEditor({position: "bottom"});
    }
});

// ———————————————————————————— Title and feature image ————————————————————————————

const title = $("pe-title");
function sizeTitle() {
    title.style.height = "auto";
    title.style.height = title.scrollHeight + "px";
}
title.addEventListener("input", () => {
    state.title = title.value.replace(/\n/g, " ");
    if (title.value !== state.title) title.value = state.title;
    sizeTitle();
    changed();
});
title.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === "ArrowDown" || e.key === "Tab") && !e.shiftKey && state.editorAPI) {
        if (e.key === "ArrowDown" && title.selectionStart !== title.value.length) return;
        e.preventDefault();
        state.editorAPI.focusEditor({position: "top"});
    }
});
window.addEventListener("resize", sizeTitle);

function showFeature(url) {
    const img = $("pe-feature-img");
    img.dataset.url = url || "";
    if (url) img.src = url; else img.removeAttribute("src");
    $("pe-feature-figure").hidden = !url;
    $("pe-feature-add").hidden = !!url;
}
$("pe-feature-add").addEventListener("click", () => $("pe-feature-file").click());
$("pe-feature-file").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    try {
        showFeature(await uploadOne(file));
        changed();
    } catch (err) { F.toastError(err); }
});
$("pe-feature-remove").addEventListener("click", () => {
    showFeature("");
    $("pe-feature-alt").value = "";
    $("pe-feature-caption").value = "";
    changed();
});
for (const id of ["pe-feature-alt", "pe-feature-caption"]) $(id).addEventListener("input", changed);

// ———————————————————————————— Settings ————————————————————————————

const settings = $("pe-settings");
function openPane(name) {
    settings.querySelectorAll(".pe-pane").forEach((p) => { p.hidden = p.dataset.pane !== name; });
    if (name === "history") loadHistory();
    previews();
}
$("pe-settings-toggle").addEventListener("click", () => {
    settings.hidden = !settings.hidden;
    $("pe-settings-toggle").setAttribute("aria-expanded", String(!settings.hidden));
    root.classList.toggle("has-settings", !settings.hidden);
    if (!settings.hidden) openPane("main");
});
settings.addEventListener("click", (e) => {
    const open = e.target.closest("[data-open-pane]");
    if (open) openPane(open.dataset.openPane);
    if (e.target.closest("[data-close-settings]")) $("pe-settings-toggle").click();
});

const TEXT_SETTINGS = ["meta_title", "meta_description", "canonical_url", "twitter_title", "twitter_description",
                       "og_title", "og_description", "codeinjection_head", "codeinjection_foot"];

function fillSettings() {
    const p = state.post || {};
    const active = document.activeElement;
    const set = (id, value) => { const el = $(id); if (el && el !== active) el.value = value || ""; };
    set("ps-slug", p.slug);
    $("ps-url").textContent = p.slug ? `${SITE_URL.replace(/^https?:\/\//, "")}/${p.slug}` : "";
    set("ps-excerpt", p.custom_excerpt);
    for (const key of TEXT_SETTINGS) set(`ps-${key}`, p[key]);
    $("ps-featured").checked = !!p.featured;
    if ($("ps-show-title")) $("ps-show-title").checked = p.show_title_and_feature_image !== false;
    if (p.published_at && active !== $("ps-date") && active !== $("ps-time")) {
        const d = new Date(p.published_at);
        $("ps-date").value = localDate(d);
        $("ps-time").value = localTime(d);
    } else if (!p.published_at) {
        $("ps-date").value = "";
        $("ps-time").value = "";
    }
    drawTokens("tags", p.tags || []);
    drawTokens("authors", p.authors || []);
    document.querySelectorAll("[data-image-field]").forEach((box) => drawImageField(box, p[box.dataset.imageField] || ""));
    settings.querySelectorAll("[data-count-for]").forEach(count);
    previews();
}

const pad = (n) => String(n).padStart(2, "0");
const localDate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const localTime = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

async function saveSetting(fields) {
    try {
        await save({fields});
    } catch (_) { fillSettings(); }
}

$("ps-slug").addEventListener("change", (e) => saveSetting({slug: e.target.value}));
$("ps-excerpt").addEventListener("change", (e) => saveSetting({custom_excerpt: e.target.value}));
$("ps-featured").addEventListener("change", (e) => saveSetting({featured: e.target.checked}));
if ($("ps-show-title")) $("ps-show-title").addEventListener("change", (e) => saveSetting({show_title_and_feature_image: e.target.checked}));
for (const key of TEXT_SETTINGS) $(`ps-${key}`).addEventListener("change", (e) => saveSetting({[key]: e.target.value}));
for (const id of ["ps-date", "ps-time"]) {
    $(id).addEventListener("change", () => {
        const date = $("ps-date").value;
        if (!date) return;
        const at = new Date(`${date}T${$("ps-time").value || "00:00"}`);
        const p = state.post || {};
        const fields = {published_at: at.toISOString()};
        if (p.status === "scheduled" && at <= new Date()) fields.status = "published";
        saveSetting(fields);
    });
}
settings.addEventListener("input", (e) => {
    const c = settings.querySelector(`[data-count-for="${e.target.id}"]`);
    if (c) count(c);
    previews();
});
function count(el) {
    const input = $(el.dataset.countFor);
    const n = input.value.length, max = +el.dataset.max;
    el.textContent = el.dataset.soft !== undefined ? `Recommended: ${max} characters. You've used ${n}`
        : `${n} / ${max}`;
    el.classList.toggle("is-over", n > max);
}

// Tags and authors: chosen ones as chips, in order (the first is primary),
// and a field that suggests the rest; a new tag name makes a tag.
function drawTokens(kind, chosen) {
    const box = $(`ps-${kind}`);
    if (box.contains(document.activeElement) && box.dataset.drawn) return;
    box.dataset.drawn = "1";
    box.textContent = "";
    chosen.forEach((item, i) => {
        const chip = document.createElement("span");
        chip.className = "pe-token" + (i === 0 ? " is-primary" : "");
        chip.textContent = item.name;
        const x = document.createElement("button");
        x.type = "button";
        x.setAttribute("aria-label", `Remove ${item.name}`);
        x.textContent = "×";
        x.addEventListener("click", () => setTokens(kind, chosen.filter((c) => c.id !== item.id)));
        chip.appendChild(x);
        box.appendChild(chip);
    });
    const input = document.createElement("input");
    input.placeholder = chosen.length ? "" : (kind === "tags" ? "Add a tag" : "Add an author");
    input.setAttribute("list", `ps-${kind}-list`);
    input.setAttribute("aria-label", kind === "tags" ? "Add a tag" : "Add an author");
    const list = document.createElement("datalist");
    list.id = `ps-${kind}-list`;
    for (const t of state[kind]) {
        if (chosen.some((c) => c.id === t.id)) continue;
        const o = document.createElement("option");
        o.value = t.name;
        list.appendChild(o);
    }
    input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === ",") {
            e.preventDefault();
            addToken(kind, chosen, input.value);
        } else if (e.key === "Backspace" && !input.value && chosen.length) {
            setTokens(kind, chosen.slice(0, -1));
        }
    });
    input.addEventListener("change", () => {
        if (state[kind].some((t) => t.name === input.value)) addToken(kind, chosen, input.value);
    });
    box.appendChild(input);
    box.appendChild(list);
}
function addToken(kind, chosen, name) {
    name = name.trim().replace(/,$/, "");
    if (!name) return;
    const known = state[kind].find((t) => t.name.toLowerCase() === name.toLowerCase());
    if (kind === "authors" && !known) { F.toast(`There's no author called ${name}.`, null, null, true); return; }
    if (chosen.some((c) => c.name.toLowerCase() === name.toLowerCase())) return;
    setTokens(kind, [...chosen, known ? {id: known.id, name: known.name} : {name}]);
}
async function setTokens(kind, items) {
    const box = $(`ps-${kind}`);
    delete box.dataset.drawn;
    await saveSetting({[kind]: items.map((i) => (i.id ? {id: i.id} : {name: i.name}))});
    if (kind === "tags") loadTags();
    box.querySelector("input") && box.querySelector("input").focus();
}
async function loadTags() {
    try { state.tags = (await api("GET", "/api/v1/tags")).tags; } catch (_) {}
}
async function loadAuthors() {
    try { state.authors = (await api("GET", "/api/v1/authors")).authors; } catch (_) {}
}

function drawImageField(box, url) {
    const key = box.dataset.imageField;
    box.textContent = "";
    if (url) {
        const img = document.createElement("img");
        img.src = url;
        img.alt = "";
        const rm = document.createElement("button");
        rm.type = "button";
        rm.className = "btn btn--ghost btn--xs";
        rm.textContent = "Remove";
        rm.addEventListener("click", () => saveSetting({[key]: ""}));
        box.append(img, rm);
    } else {
        const add = document.createElement("button");
        add.type = "button";
        add.className = "btn btn--ghost btn--xs";
        add.textContent = "Add image";
        const file = document.createElement("input");
        file.type = "file";
        file.accept = "image/*";
        file.hidden = true;
        add.addEventListener("click", () => file.click());
        file.addEventListener("change", async () => {
            if (!file.files[0]) return;
            try { saveSetting({[key]: await uploadOne(file.files[0])}); } catch (err) { F.toastError(err); }
        });
        box.append(add, file);
    }
}

// Search and social previews, as Ghost shows them beside the fields.
function previews() {
    const p = state.post || {};
    const v = (id) => ($(id) ? $(id).value : "");
    const titleText = state.title || "(Untitled)";
    const excerpt = v("ps-excerpt") || (p.excerpt || "").slice(0, 160);
    const url = `${SITE_URL}/${p.slug || ""}`;
    const image = $("pe-feature-img").dataset.url || "";
    const card = (el, img, t, d, host) => {
        el.textContent = "";
        if (img) { const i = document.createElement("img"); i.src = img; i.alt = ""; el.appendChild(i); }
        const body = document.createElement("div");
        const hEl = document.createElement("span"); hEl.className = "pv-host"; hEl.textContent = host;
        const tEl = document.createElement("strong"); tEl.textContent = t;
        const dEl = document.createElement("span"); dEl.textContent = d;
        body.append(hEl, tEl, dEl);
        el.appendChild(body);
    };
    const host = SITE_URL.replace(/^https?:\/\//, "");
    card($("pv-search"), "", v("ps-meta_title") || titleText, v("ps-meta_description") || excerpt, url.replace(/^https?:\/\//, ""));
    card($("pv-twitter"), (p.twitter_image || p.og_image || image), v("ps-twitter_title") || v("ps-meta_title") || titleText,
         v("ps-twitter_description") || v("ps-meta_description") || excerpt, host);
    card($("pv-facebook"), (p.og_image || image), v("ps-og_title") || v("ps-meta_title") || titleText,
         v("ps-og_description") || v("ps-meta_description") || excerpt, host);
}

// ———————————————————————————— History ————————————————————————————

async function loadHistory() {
    const list = $("ps-history");
    if (!state.post || !state.post.id) { list.innerHTML = '<li class="hint">Nothing saved yet.</li>'; return; }
    try {
        const {revisions} = await api("GET", `/api/v1/posts/${state.post.id}/revisions`);
        list.textContent = "";
        const REASONS = {initial_revision: "Created", explicit_save: "Saved", background_save: "Autosaved",
                         published: "Published", unpublished: "Unpublished", restored: "Restored"};
        revisions.forEach((r, i) => {
            const li = document.createElement("li");
            const info = document.createElement("div");
            info.innerHTML = "<strong></strong><span class=\"hint\"></span>";
            info.firstChild.textContent = when(r.created_at);
            info.lastChild.textContent = `${REASONS[r.reason] || r.reason}${r.created_by ? " by " + r.created_by : ""}` +
                (i === 0 ? " · Latest" : "");
            li.appendChild(info);
            if (i > 0) {
                const b = document.createElement("button");
                b.type = "button";
                b.className = "btn btn--ghost btn--xs";
                b.textContent = "Restore";
                b.addEventListener("click", () => confirmThen(`Restore this version?`,
                    `The ${KIND} goes back to how it was on ${when(r.created_at)}. The current version stays in the history.`,
                    "Restore", async () => {
                        await api("POST", `/api/v1/posts/${state.post.id}/revisions/${r.id}/restore`, {});
                        location.reload();
                    }));
                li.appendChild(b);
            }
            list.appendChild(li);
        });
    } catch (err) { list.innerHTML = ""; F.toastError(err); }
}

function confirmThen(titleText, text, yes, fn) {
    const dlg = $("confirm-modal");
    $("confirm-title").textContent = titleText;
    $("confirm-text").textContent = text;
    const btn = $("confirm-yes");
    btn.textContent = yes;
    btn.onclick = async () => {
        btn.disabled = true;
        try { await fn(); F.closeDialog(dlg); } catch (err) { F.toastError(err); } finally { btn.disabled = false; }
    };
    F.openDialog("confirm-modal");
}

$("ps-delete").addEventListener("click", () => {
    if (!state.post || !state.post.id) { location.href = "/admin/posts"; return; }
    confirmThen(`Delete this ${KIND}?`, `"${state.post.title || "(Untitled)"}" and its history will be deleted for good.`,
        "Delete", async () => {
            await api("DELETE", `/api/v1/posts/${state.post.id}`);
            state.seq = state.savedSeq;
            location.href = KIND === "page" ? "/admin/posts?type=page" : "/admin/posts";
        });
});
$("ps-duplicate").addEventListener("click", async () => {
    try {
        if (dirty()) await save();
        const d = await api("POST", `/api/v1/posts/${state.post.id}/copy`);
        location.href = `/admin/posts/${d.post.id}`;
    } catch (err) { F.toastError(err); }
});

// ———————————————————————————— Publishing ————————————————————————————

const pubModal = $("publish-modal");
function pubStep(name) {
    pubModal.querySelectorAll(".pe-publish__step").forEach((s) => { s.hidden = s.dataset.step !== name; });
}
$("pe-publish").addEventListener("click", async () => {
    if (isLive()) {
        F.setBusy($("pe-publish"), true);
        try { await save(); F.toast("Updated."); } catch (_) {} finally { F.setBusy($("pe-publish"), false); showState(); }
        return;
    }
    if (!state.title.trim() && !state.lexical) { F.toast(`Give the ${KIND} a title first.`, null, null, true); return; }
    pubStep("choose");
    $("publish-title").textContent = "Ready, set, publish.";
    $("pub-error").hidden = true;
    const later = new Date(Date.now() + 3600e3);
    $("pub-date").value = localDate(later);
    $("pub-time").value = localTime(later);
    F.openDialog("publish-modal");
});
pubModal.addEventListener("change", (e) => {
    if (e.target.name === "pub-when") $("pub-later").hidden = e.target.value !== "later";
});
function pubWhen() {
    const later = pubModal.querySelector('input[name="pub-when"]:checked').value === "later";
    return later ? new Date(`${$("pub-date").value}T${$("pub-time").value || "00:00"}`) : null;
}
$("pub-continue").addEventListener("click", () => {
    const at = pubWhen();
    if (at && !(at > new Date())) {
        $("pub-error").textContent = "Pick a time in the future to schedule it.";
        $("pub-error").hidden = false;
        return;
    }
    $("publish-title").textContent = "Ready, set, publish.";
    $("pub-summary").textContent = at ? `Your ${KIND} will be published on the site on ${when(at.toISOString())}.`
        : `Your ${KIND} will be published on the site, right now.`;
    $("pub-go").querySelector(".btn-label").textContent = at ? `Schedule ${KIND}` : `Publish ${KIND}, right now`;
    pubStep("confirm");
});
$("pub-back").addEventListener("click", () => pubStep("choose"));
$("pub-go").addEventListener("click", async () => {
    const at = pubWhen();
    F.setBusy($("pub-go"), true);
    try {
        const post = await save({extra: at ? {status: "scheduled", published_at: at.toISOString()} : {status: "published"}});
        $("publish-title").textContent = at ? "Scheduled." : "Boom! It's out there.";
        $("pub-done").textContent = at ? `It goes out on ${when(post.published_at)}.` : `That's ${post.title || "it"}, published.`;
        $("pub-view").href = `/${post.slug}`;
        $("pub-view").hidden = !!at;
        pubStep("done");
    } catch (err) {
        pubStep("choose");
        $("pub-error").textContent = err.message;
        $("pub-error").hidden = false;
    } finally { F.setBusy($("pub-go"), false); }
});
$("pe-unpublish").addEventListener("click", () => {
    const scheduled = state.post.status === "scheduled";
    confirmThen(scheduled ? `Unschedule this ${KIND}?` : `Unpublish this ${KIND}?`,
        scheduled ? "It goes back to being a draft and won't be published." : "It goes back to being a draft and comes off the site.",
        scheduled ? "Unschedule" : "Unpublish",
        async () => { await save({fields: {status: "draft"}}); showState(); });
});

$("pe-preview").addEventListener("click", async () => {
    const tab = window.open("about:blank", "_blank");
    try {
        if (!state.post || !state.post.id || (dirty() && !isLive())) await save();
        tab.location = `/p/${state.post.uuid}`;
    } catch (err) { tab.close(); F.toastError(err); }
});

// Keyboard: Ctrl/Cmd+S saves now, as in Ghost.
document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "s") {
        e.preventDefault();
        if (dirty()) save().catch(() => {});
    }
});
window.addEventListener("beforeunload", (e) => {
    if (dirty() || state.saving) {
        if (!isLive() && dirty()) save({auto: true}).catch(() => {});
        e.preventDefault();
        e.returnValue = "";
    }
});

// ———————————————————————————— Opening ————————————————————————————

async function open() {
    const id = root.dataset.id;
    await Promise.all([loadTags(), loadAuthors()]);
    let post = null;
    if (id) {
        try { post = (await api("GET", `/api/v1/posts/${id}`)).post; } catch (err) { showError(err.message); return; }
    }
    state.post = post;
    state.title = post ? post.title : "";
    state.html = post ? post.html : "";
    state.loadedFromLexical = !!(post && post.lexical);
    title.value = state.title;
    sizeTitle();
    showFeature(post ? post.feature_image : "");
    $("pe-feature-alt").value = post ? post.feature_image_alt : "";
    $("pe-feature-caption").value = post ? post.feature_image_caption : "";
    fillSettings();
    showState();
    const darkMode = document.documentElement.getAttribute("data-theme") === "dark";
    const mount = $("pe-koenig");
    mount.textContent = "";
    createRoot(mount).render(h(Editor, {
        initialLexical: post && post.lexical ? post.lexical : null,
        // A post made from HTML alone (the API, an import) opens from its HTML.
        initialHtml: post && !post.lexical ? post.html : "",
        darkMode
    }));
    if (!post) title.focus();
}
open();
