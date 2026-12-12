// Redesign D5 (approved mockup docs/private/mockups/mockup-d5-code.html): the Code page's status strip,
// "How Code works" deck and run inspector. Inject as /test.js on a desktop-enabled scratch server with the
// default fake model (tool use). Run at 1360x860 (inspector column) and 690x510 (details inline).
// The faked folder dialog picks a made-up folder holding big.py; asked to "read big.py", the fake model
// reads two ranges and answers with [1] [2]. Nothing here loads a model.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);
  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  async function waitFor(predicate, message) {
    const deadline = performance.now() + 10000;
    while (!predicate()) {
      check(performance.now() < deadline, message);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const shown = node => Boolean(node && node.getClientRects().length);
  const text = id => document.getElementById(id).textContent.trim();
  const wide = innerWidth >= 1120;
  try {
    document.getElementById('navCode').click();
    const page = document.getElementById('codePage');
    await waitFor(() => document.getElementById('codeModel').value, 'The Code model never appeared');

    // 1. The status strip: model with a lamp, context, folder, permission and tool budget.
    const strip = document.getElementById('codeStrip');
    check(strip, 'No Code status strip');
    // Small windows hide it, to keep room for the conversation.
    check(shown(strip) === (innerWidth > 720 && innerHeight > 700), 'The strip should show only in larger windows');
    await waitFor(() => text('codeStripModel') && text('codeStripModel') !== 'Checking…', 'The strip never named the model');
    check(document.querySelector('#codeStripModel .lamp'), 'The model has no lamp');
    check(text('codeStripFolder') === 'None chosen', 'Folder should say None chosen: ' + text('codeStripFolder'));
    check(text('codeStripPermission').startsWith('Read-only'), 'Permission should start Read-only');
    check(text('codeStripBudget') === 'per answer', 'The budget should wait for an answer: ' + text('codeStripBudget'));

    // 2. The new-chat deck: a pipeline and starters in instrument panels.
    const welcome = document.getElementById('codeWelcome');
    check(shown(welcome) && welcome.classList.contains('deck'), 'The welcome is not a deck');
    const pipe = welcome.querySelector('.deck-pipe .pipe');
    check(pipe && pipe.querySelectorAll('.stage').length === 5, 'The How Code works pipeline needs 5 stages');
    check(document.getElementById('codeStarters').closest('.instr'), 'The starters are not in an instrument panel');

    // 3. A folder, then an answer.
    const pick = document.getElementById('codeWorkspacePick');
    await waitFor(() => !pick.disabled, 'Choose folder stayed disabled');
    pick.click();
    await waitFor(() => !document.getElementById('codeTree').hidden, 'The folder was not chosen');
    await waitFor(() => text('codeStripFolder') !== 'None chosen', 'The strip did not show the folder');
    const question = page.querySelector('textarea');
    const send = question.form.querySelector('button[type="submit"]');
    question.value = 'Please read big.py and explain it.';
    question.dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => !send.disabled, 'Send stayed disabled');
    send.click();
    await waitFor(() => page.querySelector('#codeThread .turn .answer .citation') && !question.disabled, 'No answer arrived');
    const turn = [...page.querySelectorAll('#codeThread .turn')].at(-1);
    check(/^\d+ of 6 calls$/.test(text('codeStripBudget')), 'The budget should show calls used: ' + text('codeStripBudget'));

    // 4. Run chips under the answer.
    const chips = turn.querySelector('.run-chips');
    check(chips && chips.textContent.includes('2 references') && chips.textContent.includes('tool call'),
          'Missing run chips: ' + (chips && chips.textContent));
    check(chips.textContent.includes(' total'), 'The chips have no total time');

    // 5. The inspector: instrument panels for references, tool calls with meters, timing and permission.
    const column = document.getElementById('codeActivity');
    if (wide) {
      check(shown(column), 'No inspector column at the wide size');
      const labels = [...column.querySelectorAll('.instr .instr-label')].map(node => node.textContent);
      for (const label of ['File references', 'Tool calls', 'Timing'])
        check(labels.includes(label), 'The inspector has no ' + label + ' panel: ' + labels.join(', '));
      check(column.querySelectorAll('.tool-budget .meter').length === 2, 'The tool calls panel needs two meters');
      check(column.querySelector('.run-timing .readout'), 'The Timing panel has no readouts');
      check(column.querySelector('#codePermissionNote.instr .lamp'), 'The permission note is not an instrument panel with a lamp');
    } else {
      check(!shown(column), 'The inspector column shows at the narrow size');
      check(shown(turn.querySelector('.agent-references')), 'At the narrow size the references should stay inline');
    }
    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
