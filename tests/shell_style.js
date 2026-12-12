// Inject as /test.js on a scratch server. Redesign D3 (plan approved 2026-12-12): the sidebar, the top
// bar and the sidebar's model, GPU and status cards use the new instrument style on every page. It's a
// restyle: the same parts stay in the same places. Run at 1360x860 and 690x510.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);
  const check = (condition, message) => { if (!condition) throw new Error(message); };
  const css = (node, pseudo) => getComputedStyle(node, pseudo);
  const cyan = 'rgb(103, 232, 249)', edge = 'rgb(35, 52, 71)', instr = 'rgb(17, 29, 43)', shellColor = 'rgb(10, 18, 29)';

  try {
    const side = document.querySelector('.side');
    check(css(side).backgroundColor === shellColor, 'the sidebar is not the new shell color');
    check(side.scrollWidth <= side.clientWidth, 'the sidebar scrolls sideways');
    check(css(side).borderRightColor === edge || innerWidth <= 720, 'the sidebar edge is not the edge color');
    for (const id of ['navDashboard', 'navChat', 'navEngine']) {
      document.getElementById(id).click();
      const nav = document.getElementById(id);
      check(nav.getAttribute('aria-current') === 'page', id + ' did not open its page');
      check(css(nav).borderLeftColor === cyan || css(nav).borderBottomColor === cyan, id + ' has no cyan mark when current');
      check(css(nav.querySelector('.icon')).color === cyan, id + '’s icon is not cyan when current');
    }
    document.getElementById('navChat').click();
    check(css(document.querySelector('.bar')).backgroundColor === shellColor, 'the top bar is not the shell color');

    for (const selector of ['.model-card', '.hardware', '.status-card']) {
      const card = document.querySelector(selector);
      // Narrow windows turn the cards into one compact row with no panel boxes.
      if (innerWidth <= 720 || !card.checkVisibility({visibilityProperty: true})) continue;
      check(css(card).backgroundColor === instr, selector + ' is not an instrument panel');
      check(css(card).borderTopColor === edge, selector + ' border is not the edge color');
    }
    const heading = document.querySelector('.model-card>.line span');
    check(/Cascadia Mono|Consolas/.test(css(heading).fontFamily) && css(heading).textTransform === 'uppercase',
          'the Models heading is not an instrument label');

    const deadline = performance.now() + 10000;
    while (!document.querySelector('#gpus progress') && performance.now() < deadline) await new Promise(r => setTimeout(r, 50));
    const bar = document.querySelector('#gpus progress');
    // Browsers don't compute styles for the bar's fill (a pseudo-element), so the fill is checked by its
    // stylesheet rule and the screenshots; the track is computed.
    if (bar) check(css(bar).backgroundColor === 'rgb(30, 48, 72)', 'GPU bar tracks are not the new color');
    const fillRule = [...document.styleSheets].flatMap(sheet => [...sheet.cssRules])
      .find(rule => rule.selectorText === '#gpus progress::-webkit-progress-value');
    check(fillRule && /var\(--cyan\)/.test(fillRule.style.background), 'GPU bar fills are not cyan');
    const used = document.querySelector('#gpus .used');
    if (used) check(/Cascadia Mono|Consolas/.test(css(used).fontFamily), 'GPU numbers are not monospace');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
