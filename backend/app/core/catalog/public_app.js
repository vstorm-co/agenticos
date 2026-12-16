// Host of a public App. Only this trusted document holds files and receipts.
// The sandbox receives names and opaque IDs, never a URL, a path or a receipt.
function publicTask(config) {
  "use strict";
  const style = document.createElement("style");
  style.textContent = `
    .guest, .guest * { box-sizing: border-box }
    .guest button, .guest a { cursor:pointer; padding:7px 12px; border:1px solid #8885;
      border-radius:9px; font:500 13px/1.35 system-ui; text-decoration:none; color:CanvasText;
      background:color-mix(in srgb, CanvasText 6%, Canvas); overflow-wrap:anywhere }
    .guest button:hover { background:color-mix(in srgb, CanvasText 12%, Canvas) }
    .guest a { background:CanvasText; color:Canvas; border-color:transparent }
    .guest header { display:flex; flex-wrap:wrap; gap:8px; align-items:center }
    .guest strong { flex:1; font-size:16px; overflow-wrap:anywhere; min-width:6em }
    .guest pre { margin:18px 0 0; white-space:pre-wrap; overflow-wrap:anywhere; font:14px/1.65 system-ui;
      border:1px solid #8884; border-radius:10px; padding:18px; background:color-mix(in srgb, CanvasText 5%, Canvas) }
    dialog.guest { max-width:min(92vw,800px); max-height:85vh; border:1px solid #8885;
      border-radius:16px; padding:20px; overflow:auto; box-shadow:0 12px 40px #0002 }
    dialog.guest::backdrop { background:#0008 }
  `;
  document.head.append(style);
  const page = document.getElementById("page");
  const task = {
    id: crypto.randomUUID(),
    title: config.label,
    status: "draft",
    revision: 1,
    destination: { kind: "temporary" },
    state: {},
    state_version: 0,
    can_continue: true,
    inputs: [],
    results: [],
  };
  const inputs = new Map();
  const receipts = new Map();
  const endpoint = location.pathname + "/tasks";
  const host = document.createElement("section");
  host.className = "guest";
  host.style.cssText =
    "display:flex;align-items:center;gap:12px;padding:10px 16px;flex-wrap:wrap;border-top:1px solid #8885";
  document.body.style.cssText = "display:flex;flex-direction:column";
  page.style.minHeight = "0";
  const status = document.createElement("span");
  status.setAttribute("role", "status");
  status.style.flex = "1";
  status.textContent =
    "Temporary task · Results expire after " + config.hours + " h";
  host.append(status);
  document.body.append(host);

  const send = (data) =>
    page.contentWindow.postMessage({ ...data, n: config.n }, "*");
  const snapshot = () => send({ type: "agenticos:task", task });
  const reply = (id, value, reason) =>
    send({ type: "agenticos:task-reply", id, value, ok: !reason, reason });
  const fail = (reason) => {
    throw new Error(reason);
  };
  async function post(path, body) {
    const response = await fetch(endpoint + path, {
      method: "POST",
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      ...(body instanceof FormData
        ? { body, headers: { "X-App-Generation": config.generation } }
        : {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }),
    });
    if (!response.ok)
      fail(
        response.status === 429
          ? "busy"
          : response.status === 404
            ? "unavailable"
            : "invalid_input",
      );
    return response;
  }

  function choose(field, multiple) {
    if (!config.maxFiles || !["file", "files"].includes(config.fields[field]))
      fail("invalid");
    const picker = document.createElement("input");
    picker.type = "file";
    picker.accept = config.suffixes.map((s) => "." + s).join(",");
    picker.multiple = config.fields[field] === "files" && multiple;
    return new Promise((resolve, reject) => {
      picker.oncancel = () => reject(new Error("cancelled"));
      picker.onchange = () => {
        const files = Array.from(picker.files);
        const size = [...inputs.values(), ...files].reduce(
          (sum, f) => sum + f.size,
          0,
        );
        if (
          !files.length ||
          files.some(
            (f) =>
              !config.suffixes.includes(f.name.split(".").pop().toLowerCase()),
          ) ||
          inputs.size + files.length > config.maxFiles ||
          size > config.maxMB * 1024 * 1024
        ) {
          status.textContent =
            "Choose up to " +
            config.maxFiles +
            " files (" +
            config.suffixes.join(", ") +
            "), " +
            config.maxMB +
            " MB total.";
          reject(new Error("invalid"));
          return;
        }
        const added = files.map((file) => {
          const id = crypto.randomUUID();
          inputs.set(id, file);
          return {
            id,
            field,
            name: file.name,
            size: file.size,
            content_type: file.type,
            available: true,
          };
        });
        task.inputs.push(...added);
        resolve(added);
      };
      picker.click();
    });
  }

  async function open(id, download) {
    const meta = [...task.inputs, ...task.results].find((f) => f.id === id);
    if (!meta) fail("unknown_file");
    const blob =
      inputs.get(id) ||
      (await (await post("/files/" + id, receipts.get(id))).blob());
    const dialog = document.createElement("dialog");
    dialog.className = "guest";
    const header = document.createElement("header");
    const title = document.createElement("strong");
    title.textContent = meta.name;
    const close = document.createElement("button");
    close.textContent = "Close";
    close.onclick = () => dialog.close();
    const save = document.createElement("a");
    const url = URL.createObjectURL(
      new Blob([await blob.arrayBuffer()], { type: "application/octet-stream" }),
    );
    save.textContent = "Download";
    save.download = meta.name;
    if (!url.startsWith("blob:")) fail("unknown_file");
    save.href = url;
    header.append(title, save, close);
    dialog.append(header);
    dialog.onclose = () => {
      URL.revokeObjectURL(url);
      dialog.remove();
    };
    // Keep active formats inert, including HTML, XML and SVG.
    if (!download && /^(text\/|application\/json)/.test(meta.content_type)) {
      const preview = document.createElement("pre");
      preview.textContent = await blob.slice(0, 1024 * 1024).text();
      dialog.append(preview);
    } else if (
      !download &&
      /^image\/(png|jpeg|webp|gif)$/.test(meta.content_type)
    ) {
      const image = document.createElement("img");
      image.style.cssText = "display:block;max-width:100%;margin-top:12px";
      image.alt = meta.name;
      const reader = new FileReader();
      reader.onload = () => {
        image.src = reader.result;
      };
      reader.readAsDataURL(blob.slice(0, blob.size, meta.content_type));
      dialog.append(image);
    }
    document.body.append(dialog);
    dialog.showModal();
  }

  async function handleTask(m) {
    switch (m.op) {
      case "choose":
        return choose(m.field, m.multiple);
      case "open":
        return open(m.file, m.download);
      case "remove":
        if (!inputs.delete(m.file)) fail("unknown_file");
        task.inputs = task.inputs.filter((f) => f.id !== m.file);
        return;
      case "save":
        if (
          !m.state ||
          Array.isArray(m.state) ||
          typeof m.state !== "object" ||
          JSON.stringify(m.state).length > 65536
        )
          fail("invalid");
        task.state = m.state;
        task.state_version++;
        return;
      default:
        fail("invalid");
    }
  }

  async function execute(m) {
    if (
      typeof m.action !== "string" ||
      ![config.workflow, config.name, config.label].some(
        (s) => s.trim().toLowerCase() === m.action.trim().toLowerCase(),
      )
    )
      fail("unknown_action");
    if (!m.input || typeof m.input !== "object" || Array.isArray(m.input))
      fail("invalid_input");
    const payload = { ...m.input };
    const form = new FormData();
    for (const [field, type] of Object.entries(config.fields)) {
      if (!["file", "files"].includes(type) || !Object.hasOwn(payload, field))
        continue;
      const ids = type === "file" ? [payload[field]] : payload[field];
      if (!Array.isArray(ids)) fail("invalid_input");
      for (const id of ids) {
        if (!task.inputs.some((f) => f.id === id && f.field === field))
          fail("invalid_input");
        form.append("fields", field);
        form.append("files", inputs.get(id));
      }
      delete payload[field];
    }
    form.append("payload", JSON.stringify(payload));
    status.textContent = "Starting…";
    const ticket = await (await post("", form)).json();
    for (;;) {
      let state;
      try {
        state = await (await post("/state", ticket)).json();
      } catch (error) {
        if (error.message !== "busy") throw error;
        status.textContent = "Waiting to check progress…";
        await new Promise((resolve) => setTimeout(resolve, 10000));
        continue;
      }
      task.status = state.status;
      status.textContent = state.finished
        ? state.status === "succeeded"
          ? "Completed"
          : "Could not finish"
        : state.paused
          ? "Waiting for review…"
          : "Working…";
      for (const file of state.files) {
        receipts.set(file.id, ticket);
        task.results.push({ ...file, run_id: ticket.run_id, available: true });
        const button = document.createElement("button");
        button.textContent = file.name;
        button.onclick = () =>
          open(file.id, false).catch(() => {
            status.textContent = "File unavailable";
          });
        host.append(button);
      }
      snapshot();
      send({
        ...state,
        type: "agenticos:run-event",
        id: m.id,
        event: "progress",
        task_id: task.id,
      });
      if (state.finished) return;
      await new Promise((resolve) => setTimeout(resolve, 3000));
    }
  }
  let busy = false;
  window.addEventListener("message", async (event) => {
    const m = event.data;
    if (event.source !== page.contentWindow || !m || m.n !== config.n) return;
    if (m.type === "agenticos:task-hello") return snapshot();
    if (typeof m.id !== "string") return;
    if (m.type === "agenticos:task-request") {
      try {
        const value = await handleTask(m);
        snapshot();
        reply(m.id, value);
      } catch (error) {
        reply(
          m.id,
          null,
          ["cancelled", "invalid", "unknown_file"].includes(error.message)
            ? error.message
            : "failed",
        );
      }
    } else if (m.type === "agenticos:run") {
      const reject = (reason) =>
        send({
          type: "agenticos:run-event",
          id: m.id,
          event: "rejected",
          reason,
        });
      if (busy) return reject("busy");
      busy = true;
      try {
        await execute(m);
      } catch (error) {
        const reason = [
          "busy",
          "unavailable",
          "invalid_input",
          "unknown_action",
        ].includes(error.message)
          ? error.message
          : "failed";
        status.textContent =
          reason === "busy"
            ? "Please try again in a minute."
            : reason === "invalid_input"
              ? "Check the inputs and files."
              : "This task is unavailable.";
        reject(reason);
      } finally {
        busy = false;
      }
    }
  });
}
