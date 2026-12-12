// Inject as /test.js on a desktop-enabled scratch server with a fake model.
// The faked folder dialog picks a made-up folder holding big.py (1,200 lines). Asked to "read big.py",
// the fake model reads lines 10–12 and 30–31 and answers "… [1] … [2]." Nothing here loads a model.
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

  try {
    document.getElementById('navCode').click();
    const page = document.getElementById('codePage');
    const question = page.querySelector('textarea');
    const send = question.form.querySelector('button[type="submit"]');
    await waitFor(() => document.getElementById('codeModel').value, 'The Code model never appeared');

    // Choose the made-up folder with the real button (the dialog is faked by the server).
    const pick = document.getElementById('codeWorkspacePick');
    await waitFor(() => !pick.disabled, 'Choose folder stayed disabled');
    pick.click();
    await waitFor(() => !document.getElementById('codeTree').hidden, 'The folder was not chosen');

    question.value = 'Please read big.py and explain it.';
    question.dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => !send.disabled, 'Send stayed disabled');
    send.click();
    const turn = () => page.querySelector('#codeThread .turn:last-child');
    await waitFor(() => turn()?.querySelectorAll('.answer .citation').length === 2, 'The answer has no [1] [2] links');

    // References: one card per excerpt, in order, with its lines. At 1120 px and wider the latest
    // answer's cards are in the Activity column (C7b); below that they're in the answer.
    const visible = node => node.getClientRects().length > 0;
    const cards = [...turn().querySelectorAll('.agent-reference'),
                   ...document.querySelectorAll('#codeActivity .agent-reference')].filter(visible);
    check(cards.length === 2, 'Expected 2 file references, got ' + cards.length);
    check(cards[0].textContent.includes('[1]') && cards[0].textContent.includes('big.py') &&
          cards[0].textContent.includes('Lines 10–12'), 'Wrong first reference: ' + cards[0].textContent);
    check(cards[1].textContent.includes('[2]') && cards[1].textContent.includes('Lines 30–31'),
          'Wrong second reference: ' + cards[1].textContent);

    // Activity lists both reads.
    const activity = [...turn().querySelectorAll('.agent-activity'),
                      ...document.querySelectorAll('#codeActivity .agent-activity')].find(visible);
    check(activity && activity.querySelector('summary').textContent === 'File activity (2)',
          'Missing "File activity (2)"');
    const steps = [...activity.querySelectorAll('li')].map(li => li.textContent);
    check(steps[0] === 'Read big.py · lines 10–12 [1]' && steps[1] === 'Read big.py · lines 30–31 [2]',
          'Unexpected activity: ' + JSON.stringify(steps));

    // [2] moves focus to the second card.
    const links = [...turn().querySelectorAll('.answer .citation')];
    check(links[1].getAttribute('aria-label') === 'Show file reference 2', 'Wrong citation label');
    links[1].click();
    check(document.activeElement === cards[1], '[2] did not focus the second reference');

    // Open in preview opens the read-only preview at the cited line, and Close returns focus.
    const open = cards[0].querySelector('button');
    check(open && open.textContent === 'Open in preview' && !open.disabled, 'Missing Open in preview');
    open.click();
    await waitFor(() => document.getElementById('codePreviewStatus').textContent === 'Lines 10–409 of 1200',
                  'The preview did not open at line 10: ' + document.getElementById('codePreviewStatus').textContent);
    document.getElementById('codePreviewClose').click();
    check(document.activeElement === open, 'Closing the preview did not return focus to Open in preview');

    // After choosing the folder again, the old answer can't open the new folder's files.
    pick.click();
    await waitFor(() => page.querySelectorAll('#codeThread .turn').length === 0 ||
                        open.disabled, 'Changing folders left Open in preview enabled');
    if (open.isConnected) {
      check(open.disabled && open.title === 'From an earlier folder', 'Old Open in preview is not marked');
    }

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
