"use strict";
const $ = (id) => document.getElementById(id);
const sample = [
  {
    name: "gateway.md",
    text: "Meridian owns Atlas. Atlas routes requests to Beacon. Atlas uses Orion to process events.",
  },
  {
    name: "compute.md",
    text: "Orion runs on Delta. Orion uses Quartz for storage. The Delta cluster hosts Quartz.",
  },
  {
    name: "services.md",
    text: "Nimbus runs on Delta. Beacon uses Nimbus for metrics. Meridian manages Beacon.",
  },
];
let docs = [],
  editing = -1,
  demo = true,
  generation = 0;
function node(tag, text, cls = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = cls;
  return el;
}
function action(text, label, fn, cls) {
  const button = node("button", text, cls);
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.onclick = fn;
  return button;
}
function reset() {
  $("matches").replaceChildren();
  $("summary").textContent = "";
  $("error").textContent = "";
  $("prompt").textContent = "";
  $("usage").textContent = "";
  $("copied").textContent = "";
  $("used").value = 0;
  $("copy").disabled = true;
}
function run() {
  reset();
  const question = $("query").value.trim(),
    cap = Number($("limit").value);
  if (!question || !docs.length) {
    $("matches").append(
      node(
        "p",
        !docs.length
          ? "Paste a note or open a file to begin."
          : "Enter a question and choose Find evidence.",
        "empty",
      ),
    );
    return;
  }
  let result;
  try {
    result = Rift.search(docs, question, cap);
  } catch (e) {
    $("error").textContent = e.message;
    return;
  }
  const { candidates, included, used, prompt } = result;
  $("summary").textContent =
    included.length + " of " + candidates.length + " matches included";
  if (!candidates.length)
    $("matches").append(
      node(
        "p",
        "No shared terms. Try a name or phrase from your sources.",
        "empty",
      ),
    );
  else if (!included.length)
    $("matches").append(
      node(
        "p",
        "No complete passage fits. Increase the prompt budget.",
        "empty",
      ),
    );
  const rows = candidates.slice(0, 12);
  for (const row of included) if (!rows.includes(row)) rows.push(row);
  for (const row of rows) {
    const box = node(
      "article",
      "",
      row.reason === "Included" ? "selected" : "",
    );
    const title = node("div", "", "row");
    title.append(
      node("strong", row.source + " · #" + row.position),
      node("span", row.reason, "state"),
    );
    const excerpt = node("p", "");
    for (const token of row.text.slice(0, 600).split(/([\p{L}\p{N}]+)/u))
      excerpt.append(
        row.matched.includes(token.toLowerCase())
          ? node("mark", token)
          : document.createTextNode(token),
      );
    if (row.text.length > 600) excerpt.append("…");
    box.append(
      title,
      excerpt,
      node(
        "small",
        "BM25 " +
          row.bm25.toFixed(2) +
          "   ·   Cosine " +
          row.cosine.toFixed(2) +
          "   ·   RRF " +
          row.score.toFixed(4),
      ),
    );
    $("matches").append(box);
  }
  if (rows.length < candidates.length)
    $("matches").append(
      node("small", "Showing the first 12 matches and all included passages."),
    );
  $("used").max = cap;
  $("used").value = used;
  $("usage").textContent = used + " / " + cap + " bytes";
  $("prompt").textContent = prompt;
  $("copy").disabled = !included.length;
}
function validate(list) {
  if (
    list.length > 12 ||
    list.reduce((n, d) => n + Rift.bytes(d.text), 0) > 256000
  )
    throw new Error("Use up to 12 sources and 256 KB of text in total.");
  if (
    list.some(
      (d) =>
        !d.name ||
        d.name.length > 80 ||
        /[\[\]\u0000-\u001f]/u.test(d.name) ||
        !d.text.trim() ||
        d.text.includes("\0"),
    )
  )
    throw new Error(
      "Use a short name without brackets and nonempty plain text.",
    );
  if (new Set(list.map((d) => d.name.toLowerCase())).size !== list.length)
    throw new Error("Each source needs a different name.");
}
function setDocs(next, example = false) {
  validate(next);
  generation++;
  if (demo && !example && !next.some((doc) => docs.includes(doc)))
    $("query").value = "";
  demo = example;
  docs = next;
  $("sources").replaceChildren();
  $("total").textContent = String(docs.length);
  $("examples").hidden = !demo;
  $("mode").textContent = demo
    ? "Sample service notes · adding your own replaces these."
    : "Select a source to read or edit it.";
  $("clear").disabled = !docs.length;
  for (const [index, doc] of docs.entries()) {
    const row = node("div", "", "source row");
    const edit = action(
      doc.name,
      "Edit " + doc.name,
      () => openNote(index),
      "doc",
    );
    edit.append(
      node("small", Rift.bytes(doc.text).toLocaleString() + " bytes"),
    );
    row.append(
      edit,
      action(
        "×",
        "Remove " + doc.name,
        () =>
          setDocs(
            docs.filter((d) => d !== doc),
            demo && docs.length > 1,
          ),
        "remove",
      ),
    );
    $("sources").append(row);
  }
  run();
}
function openNote(index) {
  editing = index;
  $("heading").textContent = index === -1 ? "Add a note" : "Edit source";
  $("problem").textContent = "";
  $("name").value = docs[index]?.name || "";
  $("body").value = docs[index]?.text || "";
  $("editor").showModal();
}
$("paste").onclick = () => openNote(-1);
$("cancel").onclick = () => $("editor").close();
$("edit").onsubmit = (e) => {
  e.preventDefault();
  const item = { name: $("name").value.trim(), text: $("body").value.trim() };
  try {
    if (editing < 0) setDocs([...(demo ? [] : docs), item]);
    else setDocs(docs.map((d, i) => (i === editing ? item : d)));
    $("editor").close();
  } catch (err) {
    $("problem").textContent = err.message;
  }
};
$("editor").onclose = () => {
  $("name").value = "";
  $("body").value = "";
};
$("clear").onclick = () => {
  if (!demo && !confirm("Clear all notes in this tab?")) return;
  $("query").value = "";
  setDocs([]);
};
$("sample").onclick = () => {
  if (docs.length && !demo && !confirm("Replace your notes with the sample?"))
    return;
  $("query").value = "What runs on Delta?";
  setDocs(sample, true);
};
$("upload").onclick = () => $("files").click();
$("files").onchange = async () => {
  const files = Array.from($("files").files);
  $("files").value = "";
  const current = generation;
  if (!files.length) return;
  try {
    if (files.length > 12 || files.reduce((n, f) => n + f.size, 0) > 256000)
      throw new Error("Choose up to 12 files totaling 256 KB or less.");
    const loaded = [];
    for (const file of files) {
      if (!/\.(txt|md|log|json|csv)$/i.test(file.name))
        throw new Error("Choose TXT, MD, CSV, JSON or LOG files.");
      const text = new TextDecoder("utf-8", { fatal: true }).decode(
        await file.arrayBuffer(),
      );
      loaded.push({ name: file.name, text });
    }
    if (current === generation) setDocs([...(demo ? [] : docs), ...loaded]);
  } catch (e) {
    $("error").textContent = e.message;
  }
};
$("query").oninput = reset;
$("limit").onchange = run;
$("search").onsubmit = (e) => {
  e.preventDefault();
  run();
};
for (const b of $("examples").querySelectorAll("button"))
  b.onclick = () => {
    $("query").value = b.textContent;
    run();
  };
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("prompt").textContent);
    $("copied").textContent = "Copied";
  } catch {
    $("preview").open = true;
    const range = document.createRange();
    range.selectNodeContents($("prompt"));
    window.getSelection().removeAllRanges();
    window.getSelection().addRange(range);
    $("copied").textContent = "Text selected. Use your device’s Copy command.";
  }
};
$("sample").click();
