// Inject as /test.js on a desktop-enabled scratch server with a fake model. Run at 1360x860 (wide:
// the Activity column) and at 690x510 (narrow: details stay inline in each answer).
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
  const shown = node => Boolean(node && node.getClientRects().length);
  const wide = innerWidth >= 1120;

  try {
    document.getElementById('navCode').click();
    const page = document.getElementById('codePage');
    const question = page.querySelector('textarea');
    const send = question.form.querySelector('button[type="submit"]');
    const column = page.querySelector('aside[aria-labelledby="codeActivityTitle"]');
    check(column, 'The Activity column is missing from the markup');
    await waitFor(() => document.getElementById('codeModel').value, 'The Code model never appeared');
    check(!shown(column), 'The Activity column shows without a folder');

    const pick = document.getElementById('codeWorkspacePick');
    await waitFor(() => !pick.disabled, 'Choose folder stayed disabled');
    pick.click();
    await waitFor(() => !document.getElementById('codeTree').hidden, 'The folder was not chosen');
    check(shown(column) === wide, wide ? 'No Activity column at the wide size' : 'Activity column at the narrow size');
    if (wide) {
      check(column.textContent.includes('File reads and references for the latest answer show here.'),
            'Missing the empty state');
      check(column.textContent.includes('Read-only.') && column.textContent.includes('can’t edit, delete or run'),
            'Missing the Read-only note');
    }

    async function askCode(text) {
      const before = page.querySelectorAll('#codeThread .turn').length;
      question.value = text;
      question.dispatchEvent(new Event('input', {bubbles: true}));
      await waitFor(() => !send.disabled, 'Send stayed disabled');
      send.click();
      await waitFor(() => page.querySelectorAll('#codeThread .turn .answer').length > before &&
                          !question.disabled, 'No answer arrived');
      return [...page.querySelectorAll('#codeThread .turn')].at(-1);
    }
    const visibleCards = root => [...root.querySelectorAll('.agent-reference')].filter(shown);

    // 1. An answer that read two ranges.
    const first = await askCode('Please read big.py and explain it.');
    await waitFor(() => first.querySelectorAll('.answer .citation').length === 2, 'No [1] [2] links');
    if (wide) {
      check(visibleCards(column).length === 2, 'The column should show 2 references');
      check(column.textContent.includes('Latest answer') && column.textContent.includes('File activity (2)'),
            'The column is missing its badge or activity');
      check(visibleCards(first).length === 0, 'The latest answer shows its references twice');
      first.querySelectorAll('.answer .citation')[1].click();
      check(document.activeElement === visibleCards(column)[1], '[2] did not focus the card in the column');
    } else {
      check(visibleCards(first).length === 2 && shown(first.querySelector('.agent-activity')),
            'At the narrow size the references should stay inline');
      first.querySelectorAll('.answer .citation')[1].click();
      check(document.activeElement === visibleCards(first)[1], '[2] did not focus the inline card');
    }

    // 2. Opening a preview: at the wide size it takes the column, with "Preview | Activity (2)" tabs.
    const tabs = page.querySelector('#codePreview [role="tablist"]');
    check(tabs, 'The preview has no tab strip');
    const open = visibleCards(wide ? column : first)[0].querySelector('button');
    open.click();
    await waitFor(() => document.getElementById('codePreviewStatus').textContent === 'Lines 10–409 of 1200',
                  'The preview did not open at line 10');
    check(shown(tabs) === wide, wide ? 'No tabs at the wide size' : 'Tabs at the narrow size');
    if (wide) {
      check(!shown(column), 'The column and the preview show together');
      const [previewTab, activityTab] = tabs.querySelectorAll('[role="tab"]');
      check(previewTab.getAttribute('aria-selected') === 'true' && activityTab.textContent === 'Activity (2)',
            'Unexpected tabs: ' + tabs.textContent);
      activityTab.click();
      check(document.getElementById('codePreview').hidden && shown(column), 'The Activity tab did not bring the column back');
      check(document.activeElement === document.getElementById('codeActivityTitle'), 'Focus did not move to Activity');
    } else {
      document.getElementById('codePreviewClose').click();
    }

    // 3. A second answer with no reads: the first answer's details go back inline.
    const second = await askCode('Thanks, that helps.');
    check(visibleCards(first).length === 2, 'The earlier answer lost its references');
    if (wide) {
      check(visibleCards(column).length === 0 && column.textContent.includes('No files were read for the latest answer.'),
            'The column should describe the latest answer: ' + column.textContent);
    }
    check(!second.querySelector('.agent-reference'), 'The second answer shows references it did not use');
    check(document.documentElement.scrollWidth <= document.documentElement.clientWidth, 'The page scrolls sideways');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
