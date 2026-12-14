// Inject as /test.js on a scratch server with fake models. Run it at a full-screen size (1920x1040).
// No page scrolls when it has nothing more to show (user, 2026-12-12). Each page is opened from the
// sidebar like a user would. A scroll area may be taller than its view only by real content: the
// lowest shown child must reach the bottom of what scrolls, so empty filler never adds a scroll bar.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

  try {
    await pause(2500);
    const problems = [];
    for (const link of document.querySelectorAll('button.nav[id^=nav]')) {
      if (!link.getClientRects().length) continue;
      link.click();
      await pause(900);
      const name = link.textContent.trim();
      const doc = document.scrollingElement;
      if (doc.scrollHeight > doc.clientHeight + 1) await pause(1500);   // a moment's overflow while loading
      if (doc.scrollHeight > doc.clientHeight + 1) problems.push(`${name}: the window scrolls ` +
        `${doc.scrollHeight}>${doc.clientHeight}, tallest: ${[...document.body.children].map(node =>
          `${node.id || node.className || node.tagName} ${Math.round(node.getBoundingClientRect().bottom)}`).join(', ')}`);
      for (const area of document.querySelectorAll('*')) {
        // Pages that aren't showing stay laid out but invisible (.away), so check visibility too.
        if (!area.checkVisibility({visibilityProperty: true}) || !/(auto|scroll)/.test(getComputedStyle(area).overflowY)) continue;
        if (area.scrollHeight <= area.clientHeight + 1) continue;
        const top = area.getBoundingClientRect().top - area.scrollTop;
        let bottom = 0;
        const walk = node => {
          for (const child of node.children) {
            const style = getComputedStyle(child);
            // A display:contents box has no box of its own (checkVisibility says false), but its children show.
            if (style.display === 'contents') { walk(child); continue; }
            if (!child.checkVisibility({visibilityProperty: true})) continue;
            const box = style.backgroundColor !== 'rgba(0, 0, 0, 0)' || parseFloat(style.borderBottomWidth) > 0;
            if (box) bottom = Math.max(bottom, child.getBoundingClientRect().bottom - top);   // a card, with its padding
            if (child.children.length) walk(child);
            else if (child.textContent.trim() || /^(img|svg|input|textarea|select|canvas|iframe|button)$/i.test(child.tagName))
              bottom = Math.max(bottom, child.getBoundingClientRect().bottom - top);
          }
        };
        walk(area);
        if (bottom < area.scrollHeight - 40) {
          problems.push(`${name}: ${area.id || area.className} scrolls ${area.scrollHeight - area.clientHeight}px ` +
                        `but its content ends at ${Math.round(bottom)} of ${area.scrollHeight}`);
        }
      }
    }
    result.textContent = problems.length ? 'FAIL: ' + problems.join('; ') : 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
