// Planner step 2 (user, 2026-12-14): connect iCloud mail, read-only, on the Planner page.
// Run on the scratch server (docs/private/tools/run_page_test.py) at 1360x860 and 690x510. Its mail server and
// password vault are fakes (made-up mail, password "abcd-efgh-ijkl-mnop"), so no real account is reached.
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
  const $ = id => document.getElementById(id);
  const shown = node => node && node.checkVisibility();
  function type(input, text) {
    input.value = text;
    input.dispatchEvent(new Event('input', {bubbles: true}));
  }
  const enter = input => input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
  const sent = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    sent.push({path: new URL(typeof input === 'string' ? input : input.url, location.href).pathname, body: init?.body || ''});
    return originalFetch.call(window, input, init);
  };

  try {
    $('navPlanner').click();
    await waitFor(() => shown($('plannerConnect')), 'The iCloud connect form is not shown');
    check($('plannerPassword').type === 'password', 'The password box shows the password');
    check(/app-specific password/i.test($('plannerConnect').textContent), 'No help on which password to use');

    // A wrong password: the message says which password, and nothing is shown as connected.
    type($('plannerAddress'), 'someone@icloud.example');
    type($('plannerPassword'), 'wrong');
    enter($('plannerPassword'));
    await waitFor(() => /app-specific password/.test($('plannerMailStatus').textContent), 'No message for a wrong password');
    check(shown($('plannerConnect')), 'The form went away after a wrong password');

    // The right one: connected, the password box is cleared, and recent mail is listed as plain text.
    type($('plannerPassword'), 'abcd-efgh-ijkl-mnop');
    enter($('plannerPassword'));
    await waitFor(() => !shown($('plannerConnect')) && shown($('plannerConnected')), 'Did not show as connected');
    check($('plannerPassword').value === '', 'The password stayed in the box');
    check($('plannerConnected').textContent.includes('someone@icloud.example'), 'The address is not shown');
    await waitFor(() => $('plannerMail').querySelectorAll('li').length === 2, 'Recent mail is not listed');
    const first = $('plannerMail').querySelector('li');
    check(first.textContent.includes('Moved to Tuesday') && first.textContent.includes('Study group'), 'Newest mail is not first');
    check(/read-only/i.test($('plannerMailPanel').textContent), 'The panel does not say mail is read-only');

    // The password went to the connect route only.
    check(sent.filter(r => r.body.includes('abcd-efgh-ijkl-mnop')).every(r => r.path === '/api/planner-account-connect'),
      'The password was sent somewhere else');

    // Disconnect: back to the form, the list is cleared.
    // Steps 5 + 7: each connected account has its own row and Disconnect button.
    [...$('plannerConnected').querySelectorAll('button')].find(button => button.textContent === 'Disconnect').click();
    await waitFor(() => shown($('plannerConnect')), 'Disconnect did not show the form again');
    check(!$('plannerMail').querySelectorAll('li').length, 'Mail stayed listed after disconnecting');

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
