// Trusted code for the opaque-origin preview. Only this fixed script is
// nonced. Its private port receives the editor's allowlisted node tree.
// Keep the document, existing text nodes and the reader's scroll position.
export const liveAppFrame = String.raw`
(() => {
  const script = document.currentScript;
  const panel = script.hasAttribute("data-panel");
  const { port1: port, port2 } = new MessageChannel();
  parent.postMessage(script.dataset.channel, "*", [port2]);
  script.remove();

  const root = document.body;
  const svg = "http://www.w3.org/2000/svg";
  const targets = [];
  function patch(parent, children) {
    let node = parent.firstChild;
    for (const child of children) {
      if (typeof child === "string") {
        if (!node || node.nodeType !== Node.TEXT_NODE) {
          node = parent.insertBefore(document.createTextNode(child), node);
        } else if (node.data !== child) {
          if (child.startsWith(node.data)) node.appendData(child.slice(node.length));
          else node.data = child;
        }
        if (panel && parent.localName !== "style" && child.trim()) targets.push(node);
      } else {
        if (!node || node.localName !== child.tag || (node.namespaceURI === svg) !== child.svg) {
          const fresh = child.svg ? document.createElementNS(svg, child.tag) : document.createElement(child.tag);
          if (node) node.replaceWith(fresh);
          else parent.append(fresh);
          node = fresh;
        }
        for (const name of node.getAttributeNames()) {
          if (!child.attrs.some(pair => pair[0] === name)) node.removeAttribute(name);
        }
        for (const [name, value] of child.attrs) {
          if (node.getAttribute(name) !== value) node.setAttribute(name, value);
        }
        if (panel && ["hr","img","svg"].includes(child.tag)) targets.push(node);
        patch(node, child.children);
      }
      node = node.nextSibling;
    }
    while (node) {
      const next = node.nextSibling;
      node.remove();
      node = next;
    }
  }

  const range = document.createRange();
  function position() {
    for (let i = targets.length - 1; i >= 0; i--) {
      const node = targets[i];
      const text = node.nodeType === Node.TEXT_NODE;
      const element = text ? node.parentElement : node;
      if (getComputedStyle(element).visibility !== "visible") continue;
      if (text) {
        const end = node.data.trimEnd().length;
        range.setStart(node, end - 1);
        range.setEnd(node, end);
      }
      const rect = (text ? range : node).getBoundingClientRect();
      if (!rect.height || !rect.width) continue;
      const x = getComputedStyle(element).direction === "rtl" ? rect.left : rect.right;
      const y = text ? rect.top + rect.height / 2 : rect.bottom;
      if (x < 0 || x > innerWidth || y < 0 || y > innerHeight) return null;
      return [Math.round(x), Math.round(y), innerWidth - x < 32];
    }
    return null;
  }

  let pending;
  let scheduled = false;
  function schedule() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      if (pending) {
        const page = document.documentElement;
        const follow = panel && page.scrollHeight - innerHeight - scrollY <= 4;
        targets.length = 0;
        patch(root, pending);
        pending = undefined;
        if (follow && page.scrollHeight > innerHeight) scrollTo(0, page.scrollHeight);
      }
      port.postMessage(position());
    });
  }
  port.onmessage = event => {
    pending = event.data;
    schedule();
  };
  if (panel) {
    addEventListener("scroll", schedule, { passive: true });
    addEventListener("resize", schedule);
    root.addEventListener("load", schedule, true);
  }
})();
`;
