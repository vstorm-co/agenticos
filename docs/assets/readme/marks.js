// Use the console's local paths so that all logos render offline.
for (const item of document.querySelectorAll("[data-mark]")) {
  const mark = window.FIGURE_MARKS[item.dataset.mark];
  if (!mark) throw new Error(`Missing brand mark: ${item.dataset.mark}`);
  item.insertAdjacentHTML("afterbegin", mark);
}
