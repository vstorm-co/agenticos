// Render only the assets this signed page names. The file route rechecks the
// exact version and its sharing state on every request, including media seeks.
document.addEventListener("DOMContentLoaded", () => {
  for (const block of document.querySelectorAll("figure[data-app-file]")) {
    const {appFile, display, name, mime, width, size} = block.dataset;
    if (!/^app-file:[a-f0-9-]{36}$/.test(appFile) || !mime || !name) continue;
    const url = new URL(location.href);
    url.search = "";
    url.hash = "";
    url.pathname += "/files/" + appFile.slice(9);
    const link = document.createElement("a");
    link.href = url.href;
    link.textContent = name;
    link.style.cssText = "color:inherit;overflow-wrap:anywhere;display:block;font:500 14px/1.5 system-ui";
    const card = display === "card";
    block.style.cssText = "box-sizing:border-box;overflow:auto;max-height:100%;margin:0 auto;width:" +
      (["25", "50", "75"].includes(width) ? width : "100") + "%";
    block.replaceChildren(link);
    if (display === "link") continue;
    if (card) {
      block.style.cssText += ";padding:14px;border:1px solid #8885;border-radius:12px";
      const info = document.createElement("small");
      info.style.cssText = "font:12px system-ui;opacity:.7";
      info.textContent = mime.split("/").pop().toUpperCase() + " · " + Math.ceil(Number(size) / 1024) + " KB";
      block.append(info);
      continue;
    }
    const kind = mime.startsWith("video/") ? "video" : mime.startsWith("audio/") ? "audio" : "img";
    const media = document.createElement(kind);
    media.style.cssText = "display:block;width:100%;max-height:100%;object-fit:contain;border-radius:10px";
    // A slide has a fixed height. Shrink the preview before clipping its file link.
    if (block.parentElement?.classList.contains("object") && document.getElementById("agenticos-slides")) {
      Object.assign(block.style, {
        display: "flex", flexDirection: "column", height: "100%", justifyContent: "center",
      });
      media.style.minHeight = "0px";
      link.title = name;
      Object.assign(link.style, {
        flexShrink: "0", whiteSpace: "nowrap", textOverflow: "ellipsis", overflow: "hidden",
        fontSize: "clamp(10px, 1.5cqw, 14px)",
      });
    }
    media.addEventListener("error", () => {
      media.remove();
      link.textContent = "⚠ " + name;
    });
    if (kind === "img") {
      media.alt = name;
      media.loading = "lazy";
    } else {
      media.controls = true;
      media.preload = "metadata";
      media.playsInline = true;
    }
    media.src = mime === "application/pdf" ? url.href + "?cover=true" : url.href;
    block.prepend(media);
  }
});
