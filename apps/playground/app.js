"use strict";
const $ = (id) => document.getElementById(id);
const ns = "http://www.w3.org/2000/svg";
function svg(tag, attributes = {}) {
  const element = document.createElementNS(ns, tag);
  for (const [name, value] of Object.entries(attributes))
    element.setAttribute(name, value);
  return element;
}
function icon(id) {
  const s = svg("svg", { class: "ic", "aria-hidden": "true" });
  s.append(svg("use", { href: "#" + id }));
  return s;
}
for (let i = -13; i <= 13; i++) {
  const start = 70 + i * 3.9,
    end = 70 + i * 4.6;
  const d =
    "M0 " +
    start +
    " C115 " +
    (start - i * 6) +
    " 150 " +
    (70 + i * 8) +
    " 290 70 S416 " +
    (end - i * 10) +
    " 500 " +
    end;
  $("waves").append(
    svg("path", {
      d,
      opacity: 0.22 + (13 - Math.abs(i)) * 0.037,
      "stroke-width": i % 4 === 0 ? 1.45 : 0.75,
    }),
  );
}
function setTheme(value) {
  document.documentElement.dataset.theme = value;
  const dark = value === "dark";
  $("theme").replaceChildren(icon(dark ? "sun" : "moon"));
  $("theme").title = "Switch to " + (dark ? "light" : "dark") + " mode";
  $("theme").setAttribute("aria-label", $("theme").title);
}
try {
  setTheme(localStorage.getItem("rift-theme") === "light" ? "light" : "dark");
} catch {
  setTheme("dark");
}
$("theme").onclick = () => {
  const value =
    document.documentElement.dataset.theme === "light" ? "dark" : "light";
  setTheme(value);
  try {
    localStorage.setItem("rift-theme", value);
  } catch {}
};
$("privacy").onclick = () => $("explain").showModal();
$("dismiss").onclick = () => $("explain").close();

const sample = [
  {
    name: "README.md",
    text: "# Weather tracker\n\nThe weather script fetches seven days of daily high and low temperatures from Open-Meteo.\n\n## Quick start\n\nRun the weather script from the project folder:\n\n~~~bash\npython get_data.py\n~~~",
  },
  {
    name: "exports.md",
    text: "# Local exports\n\nThe weather script saves a chart to weather_chart.png and a table to data/weather.csv.\nExisting exports are replaced on the next run.",
  },
  {
    name: "setup.txt",
    text: "Use Python 3.10 or newer. An internet connection is required for the download.\nInstall the dependencies in a virtual environment:\n\npython -m pip install -r requirements.txt",
  },
];
let docs = [],
  turns = [],
  collection,
  editing = -1,
  demo = false,
  generation = 0,
  readerIndex = -1,
  last = null,
  shown = 0,
  noticeTimer;
function node(tag, text = "", cls = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = cls;
  return el;
}
function action(text, label, fn, cls) {
  const b = node("button", text, cls);
  b.type = "button";
  b.title = label;
  b.setAttribute("aria-label", label);
  b.onclick = fn;
  return b;
}
function notice(text) {
  clearTimeout(noticeTimer);
  $("status").textContent = text;
  noticeTimer = setTimeout(() => ($("status").textContent = ""), 2600);
}
function safeName(text) {
  return (
    text &&
    text.length <= 80 &&
    !/[\[\]\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(text)
  );
}
function setDocs(next, example = false, initialQuery = "") {
  if (
    next.length > 12 ||
    next.reduce((n, d) => n + Rift.bytes(d.text), 0) > 256000
  )
    throw new Error("Choose up to 12 files and 256 KB of text in total.");
  if (
    next.some(
      (d) => !safeName(d.name) || !d.text.trim() || d.text.includes("\0"),
    )
  )
    throw new Error(
      "Choose nonempty text files with short names, without brackets or control characters.",
    );
  if (new Set(next.map((d) => d.name.toLowerCase())).size !== next.length)
    throw new Error(
      "Each file needs a different name. Remove the earlier copy or rename the new one.",
    );
  const indexed = Rift.index(next);
  generation++;
  demo = example;
  docs = next;
  collection = indexed;
  turns = [];
  $("newChat").hidden = true;
  $("error").textContent = "";
  $("sources").replaceChildren();
  $("suggestions").replaceChildren();
  $("total").textContent = String(docs.length);
  $("mode").textContent = demo ? "Sample files" : "Your files";
  $("clear").disabled = !docs.length;
  $("sample").hidden = demo && docs.length === sample.length;
  $("hint").textContent = demo
    ? "Adding your own files replaces these samples."
    : "";
  $("overview").disabled = $("commands").disabled = !docs.length;
  for (const [index, doc] of docs.entries()) {
    const row = node("div", "", "source row");
    const file = action("", "Read " + doc.name, () => read(index), "doc");
    const glyph = node("span", "", "glyph");
    glyph.append(icon("file"));
    const meta = node("span", "", "docmeta");
    const count = doc.text.split(/\r\n?|\n/).length;
    meta.append(
      node("strong", doc.name),
      node("small", count + (count === 1 ? " line" : " lines")),
    );
    file.append(glyph, meta);
    const remove = action(
      "",
      "Remove " + doc.name,
      () => {
        setDocs(
          docs.filter((d) => d !== doc),
          demo && docs.length > 1,
        );
      },
      "square",
    );
    remove.append(icon("close"));
    row.append(file, remove);
    $("sources").append(row);
  }
  const suggestions = demo ? ["How do I run it?", "What does it save?"] : [];
  if (indexed.columns.length) {
    const label = indexed.columns[0].label;
    suggestions.push("Average " + label, "Highest " + label);
  }
  if (!demo && indexed.rows.some((r) => r.tags.includes("action")))
    suggestions.push("Action items");
  if (!demo && indexed.rows.some((r) => r.tags.includes("date")))
    suggestions.push("Dates");
  if (!demo && indexed.rows.some((r) => r.tags.includes("install")))
    suggestions.push("Setup");
  for (const q of suggestions.slice(0, 3))
    $("suggestions").append(action(q, q, () => ask(q)));
  if (initialQuery) ask(initialQuery);
  else if (docs.length) run("overview");
  else
    clearResults(
      "Add a file or paste text to start. RIFT will show a summary before you ask a question.",
    );
}
function read(index, row) {
  const doc = docs[index];
  if (!doc) return;
  readerIndex = index;
  $("filename").textContent = doc.name;
  $("location").textContent = row
    ? "Source lines " + row.start + (row.end === row.start ? "" : "–" + row.end)
    : "Original text";
  const lines = doc.text.split(/\r\n?|\n/);
  const pre = $("original");
  pre.replaceChildren();
  const start = row ? row.start - 1 : 0,
    end = row ? row.end : lines.length;
  if (start)
    pre.append(
      document.createTextNode(lines.slice(0, start).join("\n") + "\n"),
    );
  const highlight = node(
    row ? "mark" : "span",
    lines.slice(start, end).join("\n"),
  );
  pre.append(highlight);
  if (end < lines.length)
    pre.append(document.createTextNode("\n" + lines.slice(end).join("\n")));
  $("reader").showModal();
  pre.scrollTop = 0;
  if (row)
    pre.scrollTop = Math.max(0, highlight.offsetTop - pre.clientHeight / 3);
}
$("reader").onclose = () => {
  $("original").replaceChildren();
  $("filename").textContent = "";
};
$("exit").onclick = () => $("reader").close();
$("editSource").onclick = () => {
  $("reader").close();
  openNote(readerIndex);
};
function openNote(index) {
  editing = index;
  $("heading").textContent = index < 0 ? "Paste text" : "Edit this copy";
  $("problem").textContent = "";
  $("name").value = docs[index]?.name || "";
  $("body").value = docs[index]?.text || "";
  $("editor").showModal();
}
$("paste").onclick = () => openNote(-1);
$("cancel").onclick = () => $("editor").close();
$("edit").onsubmit = (e) => {
  e.preventDefault();
  let suffix = 1,
    generated = "notes.txt";
  while (docs.some((d) => d.name.toLowerCase() === generated))
    generated = "notes-" + ++suffix + ".txt";
  const item = {
    name: $("name").value.trim() || generated,
    text: $("body").value,
  };
  try {
    setDocs(
      editing < 0
        ? [...(demo ? [] : docs), item]
        : docs.map((d, i) => (i === editing ? item : d)),
    );
    $("editor").close();
  } catch (err) {
    $("problem").textContent = err.message;
  }
};
$("editor").onclose = () => {
  $("name").value = $("body").value = "";
};
$("clear").onclick = () => {
  if (!demo && !confirm("Clear all files in this tab?")) return;
  setDocs([]);
};
$("sample").onclick = () => {
  if (
    docs.length &&
    !demo &&
    !confirm("Replace the files in this tab with a sample project?")
  )
    return;
  setDocs(sample, true, "What does the script do?");
};
$("upload").onclick = () => $("files").click();
async function loadFiles(files) {
  if (!files.length) return;
  const current = generation;
  try {
    if (files.length > 12 || files.reduce((n, f) => n + f.size, 0) > 256000)
      throw new Error("Choose up to 12 files totaling 256 KB or less.");
    const loaded = [];
    for (const file of files) {
      if (!/\.(txt|md|log|json|csv)$/i.test(file.name))
        throw new Error(
          "Choose a TXT, MD, CSV, JSON or LOG file. PDFs require the full engine.",
        );
      const text = new TextDecoder("utf-8", { fatal: true }).decode(
        await file.arrayBuffer(),
      );
      loaded.push({ name: file.name, text });
    }
    if (current === generation) setDocs([...(demo ? [] : docs), ...loaded]);
  } catch (e) {
    $("error").textContent =
      e instanceof TypeError
        ? "Save your files as UTF-8 text and try again."
        : e.message;
  }
}
$("files").onchange = () => {
  const files = Array.from($("files").files);
  $("files").value = "";
  void loadFiles(files);
};
document.addEventListener("dragover", (e) => {
  if (e.dataTransfer.types.includes("Files")) {
    e.preventDefault();
    $("upload").classList.add("drag");
  }
});
document.addEventListener("dragleave", (e) => {
  if (!e.relatedTarget) $("upload").classList.remove("drag");
});
document.addEventListener("drop", (e) => {
  e.preventDefault();
  $("upload").classList.remove("drag");
  if (!document.querySelector("dialog[open]"))
    void loadFiles(Array.from(e.dataTransfer.files));
});

function citation(row) {
  return action(
    Rift.cite(row),
    "Read " + Rift.cite(row),
    () =>
      read(
        docs.findIndex((d) => d.name === row.source),
        row,
      ),
    "cite",
  );
}
function extract(row, detail = false) {
  const article = node("article");
  const p = node("p");
  // Limit DOM work for huge single-line documents. The full line is always accessible.
  const text = row.text.slice(0, 900);
  if (detail) {
    for (const token of text.split(/([\p{L}\p{N}]+)/u))
      p.append(
        row.matches.includes(Rift.root(token.toLowerCase()))
          ? node("mark", token)
          : document.createTextNode(token),
      );
  } else p.textContent = text;
  if (text.length !== row.text.length) p.append("…");
  if (row.text) article.append(p);
  if (row.code) {
    const code = node(
      "pre",
      row.code.slice(0, 1200) + (row.code.length > 1200 ? "\n…" : ""),
    );
    article.append(code);
  }
  const meta = node("div", "", "row meta");
  meta.append(citation(row));
  if (detail) {
    if (row.duplicate) meta.append(node("small", "Duplicate"));
    if (!last.result.overview && !last.result.commands && row.matches.length)
      meta.append(
        node("small", "Matches " + row.matches.slice(0, 6).join(", ")),
      );
  }
  article.append(meta);
  return article;
}
function clearResults(message, mode = "ask") {
  last = null;
  shown = 0;
  if (mode !== "ask") $("query").value = "";
  $("resetQuery").hidden = !$("query").value;
  for (const id of [
    "answer",
    "matches",
    "prompt",
    "summary",
    "usage",
    "found",
    "error",
    "status",
  ])
    $(id).replaceChildren();
  $("evidence").open = $("preview").open = false;
  $("evidence").hidden = $("preview").hidden = $("answerFoot").hidden = true;
  $("copyAnswer").disabled = $("download").disabled = $("copy").disabled = true;
  $("used").value = 0;
  $("resultTitle").textContent = "Answer";
  $("overview").setAttribute("aria-pressed", String(mode === "overview"));
  $("commands").setAttribute("aria-pressed", String(mode === "commands"));
  if (message) $("answer").append(node("p", message, "message"));
}
function pageMatches() {
  const rows = last.result.candidates;
  for (const row of rows.slice(shown, shown + 8))
    $("matches").append(extract(row, true));
  shown += 8;
  $("more").hidden = shown >= rows.length;
}
function promptPreview() {
  if (!last) return;
  const limit = Number($("limit").value);
  const data = Rift.pack(last.result, last.question, limit, last.history);
  $("prompt").textContent = data.included.length
    ? data.prompt
    : "No complete passage fits. Increase the byte limit or shorten your question.";
  $("copy").disabled = !data.included.length;
  $("usage").textContent = data.included.length
    ? data.used + " / " + limit + " bytes"
    : "";
  $("used").max = limit;
  $("used").value = data.included.length ? data.used : 0;
}
function run(mode = "ask") {
  clearResults("", mode);
  const q =
    mode === "commands"
      ? "Find commands"
      : mode === "overview"
        ? "Summarize the files"
        : $("query").value.trim();
  if (!docs.length || !q) {
    clearResults(
      !docs.length
        ? "Add files or paste text before asking a question."
        : "Type a question or choose Summarize.",
    );
    return;
  }
  const history = mode === "ask" ? turns : [];
  const follow = /\b(it|its|them|their|that|these|those|same)\b|^(and |what about |how about |tell me more)/i.test(q);
  const hint = follow ? history.at(-1)?.question : "";
  const result = Rift.rank(collection, q, mode, hint);
  last = { result, question: q, history };
  if (mode === "ask" && result.answer.length) {
    turns = [...turns.slice(-3), { question: q, answer: result.answer[0].text.slice(0, 480) }];
    $("newChat").hidden = false;
  }
  const { candidates, answer, overview, commands, live, relatedOnly } = result;
  $("resultTitle").textContent = result.computed
    ? "Calculation"
    : commands
      ? "Commands"
      : overview
        ? "Summary"
        : answer.length
          ? "Answer"
          : "No direct answer";
  if (!answer.length) {
    const message = result.missingColumn
      ? "Use the exact name of a numeric CSV column, such as “average sales”. Every row needs a number. Remove blank cells, units and thousands separators before calculating."
      : live
        ? "RIFT can’t check live conditions or forecasts. It only reads your files. Ask what the file says about a topic instead."
        : commands
          ? "No commands or fenced code blocks found. Try Summarize to see the main points."
          : relatedOnly && candidates.length
            ? "The files mention this topic. Check the related lines below for details."
            : "No matching passage found. Try a specific name, a topic, or a quoted phrase from your files.";
    $("answer").append(node("p", message, "message"));
  } else {
    for (const row of answer) $("answer").append(extract(row));
    $("copyAnswer").disabled = $("download").disabled = false;
    $("answerFoot").hidden = false;
    const n = new Set(answer.map((r) => r.source)).size;
    $("summary").textContent =
      answer.length +
      (answer.length === 1 ? " excerpt" : " excerpts") +
      " from " +
      n +
      (n === 1 ? " file" : " files");
    if (result.computed)
      $("summary").textContent =
        "Calculated per file from complete numeric columns.";
    if (commands)
      $("summary").textContent =
        "Showing " +
        answer.length +
        " of " +
        candidates.length +
        " blocks. Review before running.";
  }
  if (candidates.length) {
    $("found").textContent = String(candidates.length);
    $("evidence").hidden = $("inspect").hidden = !!result.computed;
    $("preview").hidden = false;
    if (!answer.length) $("evidence").open = true;
    if (!result.computed) pageMatches();
    promptPreview();
  }
}
function ask(text) {
  $("query").value = text;
  run();
}
$("newChat").onclick = () => {
  turns = [];
  $("newChat").hidden = true;
  $("query").value = "";
  clearResults("Ask a question about your files.");
  $("query").focus();
};
$("overview").onclick = () => run("overview");
$("commands").onclick = () => run("commands");
$("more").onclick = pageMatches;
$("inspect").onclick = () => {
  $("evidence").open = true;
  $("evidence").scrollIntoView({ block: "nearest" });
};
$("query").oninput = () =>
  clearResults(
    "Press Enter or choose Ask RIFT to search the files in this tab.",
  );
$("resetQuery").onclick = () => {
  run("overview");
  $("query").focus();
};
$("limit").onchange = promptPreview;
$("search").onsubmit = (e) => {
  e.preventDefault();
  run();
};
function plain() {
  return (
    last.question +
    "\n\n" +
    last.result.answer
      .map((r) =>
        [r.text, r.code, "[" + Rift.cite(r) + "]"].filter(Boolean).join("\n"),
      )
      .join("\n\n")
  );
}
async function copy(text, element) {
  try {
    await navigator.clipboard.writeText(text);
    notice("Copied to clipboard");
  } catch {
    const range = document.createRange();
    range.selectNodeContents(element);
    window.getSelection().removeAllRanges();
    window.getSelection().addRange(range);
    notice("Text selected. Use your device’s Copy command.");
  }
}
$("copy").onclick = () => copy($("prompt").textContent, $("prompt"));
$("copyAnswer").onclick = () => copy(plain(), $("answer"));
$("download").onclick = () => {
  const link = document.createElement("a");
  link.download = "rift-answer.txt";
  link.href = URL.createObjectURL(
    new Blob([plain()], { type: "text/plain;charset=utf-8" }),
  );
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};
$("sample").click();
