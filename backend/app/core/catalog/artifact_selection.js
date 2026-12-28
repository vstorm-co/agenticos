// Member frames have an opaque origin. Send positions out to the console so
// the App never receives comments, author identities, or even the chosen quotes.
(function () {
  if (parent === window) return;
  let dragging = false;
  function selectedText() {
    const selection = window.getSelection();
    const quote = selection && !selection.isCollapsed ? selection.toString().slice(0, 8000) : "";
    const rect = quote && selection.getRangeAt(0).getBoundingClientRect();
    parent.postMessage({
      type: "agenticos:quote", quote,
      x: rect && rect.left + rect.width / 2, top: rect && rect.top, bottom: rect && rect.bottom,
    }, "*");
  }
  document.addEventListener("pointerdown", () => { dragging = true; }, true);
  function finish() { dragging = false; selectedText(); }
  document.addEventListener("pointerup", finish, true);
  document.addEventListener("pointercancel", finish, true);
  document.addEventListener("selectionchange", () => { if (!dragging) selectedText(); });
  document.addEventListener("keyup", selectedText);

  // Index all visible blocks for uniqueness, but only measure words on screen.
  function report() {
    if (!document.body) return;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    const boxes = [];
    let text = "";
    let lastBlock;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const el = node.parentElement;
      if (!el || el.closest("script,style,noscript,textarea,select") || !el.getClientRects().length) continue;
      const block = el.closest("p,div,h1,h2,h3,h4,h5,h6,li,td,th,section,figure,pre");
      const value = node.data;
      if (text && block !== lastBlock && !text.endsWith(" ")) text += " ";
      lastBlock = block;
      range.selectNodeContents(node);
      const bounds = range.getBoundingClientRect();
      const visible = bounds.bottom >= 0 && bounds.top < innerHeight;
      for (const match of value.matchAll(/\s+|\S+/gu)) {
        const word = match[0];
        if (/\s/u.test(word[0])) {
          if (!text.endsWith(" ")) text += " ";
          continue;
        }
        const start = text.length;
        text += word;
        if (text.length > 1000000) {
          parent.postMessage({type:"agenticos:layout", text:"", boxes:[]}, "*");
          return;
        }
        if (!visible || boxes.length >= 4096) continue;
        range.setStart(node, match.index);
        range.setEnd(node, match.index + word.length);
        for (const r of range.getClientRects()) {
          if (r.bottom > 0 && r.top < innerHeight && r.width && boxes.length < 4096)
            boxes.push([start, text.length, r.left, r.top, r.width, r.height]);
        }
      }
    }
    parent.postMessage({type:"agenticos:layout", text, boxes}, "*");
  }
  let pending = 0;
  let observing = false;
  const observer = new MutationObserver(schedule);
  function schedule() {
    if (!observing || pending) return;
    pending = requestAnimationFrame(() => { pending = 0; if (observing) report(); });
  }
  function moved() {
    if (!window.getSelection()?.isCollapsed) selectedText();
    schedule();
  }
  window.addEventListener("scroll", moved, true);
  window.addEventListener("resize", moved);
  document.addEventListener("load", schedule, true);
  document.addEventListener("transitionend", schedule, true);
  window.addEventListener("message", (event) => {
    if (event.source !== parent || event.data?.type !== "agenticos:measure") return;
    observing = event.data.enabled === true;
    observer.disconnect();
    if (observing) {
      observer.observe(document, {subtree:true, childList:true, characterData:true, attributes:true, attributeFilter:["hidden", "class", "style"]});
      schedule();
      document.fonts?.ready.then(schedule);
    }
  });
})();
