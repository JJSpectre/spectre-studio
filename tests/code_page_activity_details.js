// Inject as /test.js on a desktop-enabled scratch server with a fake model. Run at 1360x860 and 690x510.
// The faked folder dialog picks a made-up folder holding big.py and a made-up .env. Asked to
// "list and read", the fake model lists the root, reads big.py lines 10–12 and asks for .env, which the
// server refuses. Nothing here loads a model or reads real files.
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

  try {
    document.getElementById('navCode').click();
    const page = document.getElementById('codePage');
    const question = page.querySelector('textarea');
    const send = question.form.querySelector('button[type="submit"]');
    await waitFor(() => document.getElementById('codeModel').value, 'The Code model never appeared');
    const pick = document.getElementById('codeWorkspacePick');
    await waitFor(() => !pick.disabled, 'Choose folder stayed disabled');
    pick.click();
    await waitFor(() => !document.getElementById('codeTree').hidden, 'The folder was not chosen');

    question.value = 'Please list and read the project.';
    question.dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => !send.disabled, 'Send stayed disabled');
    send.click();
    await waitFor(() => page.querySelector('#codeThread .answer .citation') && !question.disabled, 'No answer');

    // The details are in the Activity column at the wide size, and in the answer below it.
    const activity = [...page.querySelectorAll('.agent-activity')].find(shown);
    check(activity, 'No visible activity');
    if (!activity.open) activity.querySelector('summary').click();
    check(activity.querySelector('summary').textContent === 'File activity (3)',
          'Unexpected summary: ' + activity.querySelector('summary').textContent);
    const lines = [...activity.querySelectorAll('li')].map(li => li.textContent);
    check(lines.length === 3, 'Expected 3 activity lines: ' + JSON.stringify(lines));
    check(lines[0] === 'Listed the folder root · 1 entry · excluded files hidden', 'Listing line: ' + lines[0]);
    check(lines[1] === 'Read big.py · lines 10–12 [1]', 'Read line: ' + lines[1]);
    check(lines[2] === 'Refused .env: This file is excluded from workspace access.', 'Refusal line: ' + lines[2]);
    const refused = activity.querySelectorAll('li')[2];
    check(refused.classList.contains('refused') && refused.querySelector('svg use')?.getAttribute('href') === '#i-alert',
          'The refusal needs its warning icon, not color alone');
    const meter = activity.querySelector('.tool-meter');
    check(meter && /^3 of 6 tool calls · [\d,]+ of 48,000 characters$/.test(meter.textContent),
          'Unexpected meter: ' + meter?.textContent);
    check(!document.body.textContent.includes('made-up-page-secret'), 'The .env contents reached the page');
    check(document.documentElement.scrollWidth <= document.documentElement.clientWidth, 'The page scrolls sideways');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
