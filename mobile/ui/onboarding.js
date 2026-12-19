/**
 * The phone's first run: scan the code the console shows, or type the address.
 * Either way the console takes over from there, signed in or at its sign-in page.
 * Somebody with neither is told what a server is and where the desktop app is.
 */

const { invoke } = window.__TAURI__.core;

const screens = [...document.querySelectorAll("[data-screen]")];
const welcomeError = document.querySelector('[data-screen="welcome"] .error');
const form = document.getElementById("address-form");
const field = document.getElementById("server");
const formError = form.querySelector(".error");
const noServerError = document.querySelector(
  '[data-screen="no-server"] .error',
);
// The same release page the console's desktop install prompt and the docs link to.
const DESKTOP_DOWNLOAD =
  "https://github.com/vstorm-co/agenticos/releases/latest";

function show(name, focus = true) {
  for (const screen of screens) screen.hidden = screen.dataset.screen !== name;
  if (name === "address" && focus) field.focus();
}

function say(element, message) {
  element.textContent = String(message);
  element.hidden = false;
}

for (const button of document.querySelectorAll("[data-go]")) {
  button.addEventListener("click", () => show(button.dataset.go));
}

/** The camera, asked for once, with a way to the system settings if it was refused. */
async function scan() {
  const scanner = window.__TAURI__.barcodeScanner;
  if (!scanner)
    throw new Error(
      "This device has no camera to scan with. Enter the address instead.",
    );
  let permission = await scanner.checkPermissions();
  if (permission === "prompt" || permission === "prompt-with-rationale") {
    permission = await scanner.requestPermissions();
  }
  if (permission !== "granted") {
    await scanner.openAppSettings();
    throw new Error("Allow AgenticOS to use the camera, then scan again.");
  }
  const result = await scanner.scan({
    windowed: false,
    formats: [scanner.Format.QRCode],
  });
  return result.content;
}

document
  .querySelector('[data-action="scan"]')
  .addEventListener("click", async () => {
    welcomeError.hidden = true;
    try {
      const link = await scan();
      await invoke("pair_with", { link });
    } catch (message) {
      say(welcomeError, message instanceof Error ? message.message : message);
    }
  });

document
  .querySelector('[data-action="desktop"]')
  .addEventListener("click", async () => {
    noServerError.hidden = true;
    try {
      await window.__TAURI__.opener.openUrl(DESKTOP_DOWNLOAD);
    } catch {
      say(
        noServerError,
        `Could not open the download page. On your computer, go to ${DESKTOP_DOWNLOAD}`,
      );
    }
  });

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  formError.hidden = true;
  const submit = form.querySelector(".filled");
  submit.disabled = true;
  try {
    await invoke("connect", {
      url: field.value,
      name: document.getElementById("server-name").value || null,
    });
  } catch (message) {
    say(formError, message);
    submit.disabled = false;
  }
});

Promise.all([invoke("server_url"), invoke("startup_notice")])
  .then(([url, notice]) => {
    if (url) field.value = url;
    if (notice) {
      show("address", false);
      say(formError, notice);
    }
  })
  .catch((message) => say(welcomeError, message));

// Build labels with textContent: a saved name is user input, never HTML.
Promise.all([invoke("mobile_settings"), invoke("mobile_servers")])
  .then(([settings, servers]) => {
    const list = document.getElementById("saved-servers");
    list.hidden = servers.length === 0;
    for (const server of servers) {
      const row = document.createElement("div");
      const open = document.createElement("button");
      open.className = "saved-server";
      const initial = document.createElement("span");
      initial.className = "initial";
      initial.setAttribute("aria-hidden", "true");
      initial.textContent = (server.name.trim()[0] ?? "?").toUpperCase();
      const text = document.createElement("span");
      text.className = "text";
      const title = document.createElement("strong");
      title.textContent = server.name;
      const address = document.createElement("span");
      address.textContent = server.url;
      text.append(title, address);
      const chevron = document.createElement("span");
      chevron.className = "chevron";
      chevron.setAttribute("aria-hidden", "true");
      open.append(initial, text, chevron);
      open.addEventListener("click", async () => {
        open.disabled = true;
        try {
          await invoke("connect", { url: server.url, name: server.name });
        } catch (error) {
          say(welcomeError, error);
          open.disabled = false;
        }
      });
      row.append(open);
      if (server.url !== settings.active && !settings.locked_server) {
        const remove = document.createElement("button");
        remove.className = "remove-server";
        remove.textContent = "Remove";
        remove.setAttribute("aria-label", `Remove ${server.name}`);
        remove.addEventListener("click", async () => {
          remove.disabled = true;
          try {
            await invoke("forget_server", { url: server.url });
            row.remove();
            list.hidden = list.childElementCount === 0;
          } catch (error) {
            say(welcomeError, error);
            remove.disabled = false;
          }
        });
        row.append(remove);
      }
      list.append(row);
    }
  })
  .catch((error) => say(welcomeError, error));
