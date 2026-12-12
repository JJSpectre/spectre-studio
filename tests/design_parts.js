// Inject as /test.js on a scratch server. D1 of the redesign (approved 2026-12-12): the shared
// "instrument" styles exist and look as DESIGN_SPEC "Long-term visual direction" says. Each part is
// built from the page's own CSS classes; no page uses them yet, so nothing else may change.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);
  const check = (condition, message) => { if (!condition) throw new Error(message); };

  try {
    const root = getComputedStyle(document.documentElement);
    const want = {'--deck': '#080e17', '--instr': '#111d2b', '--edge': '#233447', '--cyan': '#67e8f9', '--muted': '#94a3b8'};
    for (const [name, value] of Object.entries(want)) {
      check(root.getPropertyValue(name).trim().toLowerCase() === value, `${name} is not ${value}`);
    }
    check(/Cascadia Mono|Consolas/.test(root.getPropertyValue('--mono')), '--mono has no monospace font');

    const box = document.createElement('div');
    box.innerHTML = '<section class="instr"><h3><span class="instr-label">Timing</span></h3>' +
      '<div class="readout"><b>0.21 s</b><span>search</span></div>' +
      '<div class="meter"><i style="width:40%"></i></div>' +
      '<span class="data-chip"><b>3</b> sources</span><span class="lamp"></span><span class="lamp off"></span></section>';
    document.body.append(box);
    const panel = box.querySelector('.instr'), style = getComputedStyle(panel);
    check(style.borderTopColor === 'rgb(35, 52, 71)', 'the panel border is not the edge color');
    check(getComputedStyle(panel, '::before').borderTopColor === 'rgb(103, 232, 249)', 'the panel has no cyan corner bracket');
    const label = getComputedStyle(box.querySelector('.instr-label'));
    check(label.textTransform === 'uppercase' && /Cascadia Mono|Consolas/.test(label.fontFamily), 'the label is not uppercase monospace');
    check(label.color === 'rgb(103, 232, 249)', 'the label is not cyan');
    check(getComputedStyle(box.querySelector('.readout b')).fontVariantNumeric.includes('tabular-nums'), 'readout numbers are not tabular');
    const fill = box.querySelector('.meter i').getBoundingClientRect(), track = box.querySelector('.meter').getBoundingClientRect();
    check(track.height >= 3 && Math.abs(fill.width - track.width * 0.4) < 2, 'the meter does not fill to its width');
    check(getComputedStyle(box.querySelector('.data-chip')).borderRadius === '999px', 'the data chip is not round');
    check(getComputedStyle(box.querySelector('.lamp')).backgroundColor === 'rgb(79, 221, 106)', 'the lamp is not the good color');
    check(getComputedStyle(box.querySelector('.lamp.off')).backgroundColor === 'rgba(0, 0, 0, 0)', 'an off lamp is filled');
    box.remove();
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
