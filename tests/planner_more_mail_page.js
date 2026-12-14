// Planner steps 5 + 7 (user, 2026-12-14): Gmail (app password) and Hotmail (Microsoft sign-in) beside iCloud on
// the Planner page. Run on the scratch server (docs/private/tools/run_page_test.py) at 1360x860 and 690x510. Its
// mail servers and vault are fakes (made-up mail, password "abcd-efgh-ijkl-mnop"). The Microsoft sign-in itself is
// covered by tests/test_planner_more_mail.py; here only a refused Client ID is tried, which never opens a browser.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  async function waitFor(predicate, message) {
    const deadline = performance.now() + 15000;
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
  function choose(kind) {
    $('plannerKind').value = kind;
    $('plannerKind').dispatchEvent(new Event('change', {bubbles: true}));
  }
  const enter = input => input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
  const options = () => [...$('plannerKind').options].map(option => option.textContent);
  const rows = () => [...$('plannerConnected').querySelectorAll('.account')];

  try {
    $('navPlanner').click();
    await waitFor(() => shown($('plannerConnect')), 'The connect form is not shown');
    check(options().join() === 'iCloud,Gmail,Hotmail', 'The accounts to connect are wrong: ' + options().join());

    // Each account explains its own sign-in.
    choose('gmail');
    check(/Gmail app password/.test($('plannerConnectHelp').textContent) && /2-Step Verification/.test($('plannerConnectHelp').textContent),
      'Gmail does not say which password to use');
    check(shown($('plannerPassword')) && !shown($('plannerClientId')), 'Gmail shows the wrong boxes');
    choose('hotmail');
    check(!shown($('plannerPassword')) && shown($('plannerClientId')), 'Hotmail shows a password box or no Client ID box');
    check($('plannerConnectButton').textContent === 'Sign in with Microsoft', 'Hotmail does not sign in with Microsoft');
    check(/entra\.microsoft\.com/.test($('plannerConnectHelp').textContent), 'Hotmail does not say where to get a Client ID');
    type($('plannerAddress'), 'someone@hotmail.example');
    type($('plannerClientId'), 'not-an-id');
    $('plannerConnectButton').click();
    await waitFor(() => /Client ID/.test($('plannerMailStatus').textContent), 'A bad Client ID got no message');
    check(!rows().length, 'Hotmail shows as connected after a refused Client ID');

    // Gmail with an app password.
    choose('gmail');
    type($('plannerAddress'), 'someone@gmail.example');
    type($('plannerPassword'), 'abcd-efgh-ijkl-mnop');
    enter($('plannerPassword'));
    await waitFor(() => rows().length === 1 && rows()[0].textContent.includes('Gmail · someone@gmail.example'),
      'Gmail did not show as connected');
    check(!shown($('plannerConnect')) && shown($('plannerAddAccount')), 'Connect another account is not offered');
    check($('plannerPassword').value === '', 'The password stayed in the box');
    await waitFor(() => $('plannerMail').querySelectorAll('li').length === 2, 'Gmail mail is not listed');

    // Then iCloud: only the accounts not yet connected are offered, and mail from both is listed.
    $('plannerAddAccount').click();
    check(shown($('plannerConnect')) && options().join() === 'iCloud,Hotmail', 'The form offers a connected account');
    choose('icloud');
    type($('plannerAddress'), 'someone@icloud.example');
    type($('plannerPassword'), 'abcd-efgh-ijkl-mnop');
    enter($('plannerPassword'));
    await waitFor(() => rows().length === 2, 'iCloud did not join Gmail');
    await waitFor(() => $('plannerMail').querySelectorAll('li').length === 4, 'Mail from both accounts is not listed');
    check(/Gmail/.test($('plannerMail').textContent) && /iCloud/.test($('plannerMail').textContent),
      'The mail list does not say which account each message is from');

    // Find reads both accounts; each card says which account its mail came from.
    await waitFor(() => !$('plannerFind').disabled, 'Find events and tasks is not ready');
    $('plannerFind').click();
    const cards = () => [...document.querySelectorAll('#plannerFound .find')];
    await waitFor(() => cards().length === 4, 'Suggestions from both accounts did not appear');
    check(cards().some(card => card.querySelector('.acct').textContent === 'Gmail') &&
      cards().some(card => card.querySelector('.acct').textContent === 'iCloud'), 'Cards do not name their account');

    // Disconnect Gmail: iCloud stays, Gmail's mail leaves the list.
    const gmail = rows().find(row => row.textContent.includes('Gmail'));
    [...gmail.querySelectorAll('button')].find(button => button.textContent === 'Disconnect').click();
    await waitFor(() => rows().length === 1 && rows()[0].textContent.includes('iCloud'), 'Disconnect removed the wrong account');
    await waitFor(() => $('plannerMail').querySelectorAll('li').length === 2 && !/Gmail/.test($('plannerMail').textContent),
      "Gmail's mail stayed listed");

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
