// Web search W5: the Settings page's web search group. Run with the scratch server, its fake docker
// command and fake SearXNG (docs/private/tools/run_page_test.py), at 1360x860 and 690x510.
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

  async function status() {
    const token = document.querySelector('meta[name="study-token"]').content;
    const response = await fetch('/api/web-search', {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Study-Token': token}, body: '{}'});
    check(response.ok, 'Could not read the web search status');
    return response.json();
  }

  const visible = id => {
    const node = document.getElementById(id);
    return node && !node.hidden && node.getClientRects().length > 0;
  };
  const state = () => document.getElementById('webState').textContent.trim();

  try {
    document.getElementById('navSettings').click();
    document.getElementById('setPick').value = 'web';
    document.getElementById('setPick').dispatchEvent(new Event('change'));
    const page = document.getElementById('settingsPage');
    await waitFor(() => state() === 'Not set up', 'The SearXNG card did not say Not set up');
    check(page.textContent.includes('Allow web search'), 'The web search group is missing');
    // Always on by default (user, 2026-12-14): allowed, and nothing asks first.
    check(document.getElementById('webAllowed').checked, 'Web search should start turned on');
    check(!document.getElementById('webAskFirst').checked, 'Ask before each search should start off');
    check(visible('webSetup') && !visible('webStart') && !visible('webStop') && !visible('webTest'),
      'Only Set up should be offered before SearXNG is set up');

    // Set up asks first, naming the download and its size; Cancel has focus and sends nothing.
    document.getElementById('webSetup').click();
    const dialog = document.getElementById('webSetupDialog');
    await waitFor(() => dialog.open, 'The set-up dialog did not open');
    check(dialog.textContent.includes('101 MB'), 'The dialog does not give the download size');
    check(dialog.textContent.includes('searxng/searxng'), 'The dialog does not name the image');
    check(document.activeElement === document.getElementById('webSetupCancel'), 'Cancel should have focus');
    document.getElementById('webSetupCancel').click();
    await waitFor(() => !dialog.open, 'Cancel did not close the dialog');
    check(state() === 'Not set up', 'Cancel changed the state');

    document.getElementById('webSetup').click();
    await waitFor(() => dialog.open, 'The set-up dialog did not open again');
    document.getElementById('webSetupGo').click();
    await waitFor(() => state() === 'Stopped', 'Set up did not end with SearXNG stopped');
    check(!dialog.open, 'The dialog stayed open after setting up');
    check(visible('webStart') && !visible('webSetup'), 'Start should replace Set up');

    document.getElementById('webStart').click();
    await waitFor(() => state() === 'Running', 'Start did not end with SearXNG running');
    check(visible('webStop') && visible('webTest') && !visible('webStart'), 'Running should offer Stop and Test');

    document.getElementById('webTest').click();
    await waitFor(() => visible('webEngines'), 'Test search did not show the engines that replied');
    const engines = document.getElementById('webEngines').textContent;
    check(engines.includes('bing') && engines.includes('wikipedia'), 'Engines that replied are missing');
    check(document.getElementById('webNote').textContent.includes('google'),
      'The engine that did not answer is not named');

    // Turning it off is saved.
    document.getElementById('webAllowed').click();
    let saved = null;
    for (let tries = 0; tries < 200 && !(saved && !saved.allowed); tries++) {
      saved = (await status()).settings;
      if (saved.allowed) await new Promise(resolve => setTimeout(resolve, 25));
    }
    check(!saved.allowed && !saved.ask_first, 'Turning web search off was not saved');

    document.getElementById('webStop').click();
    await waitFor(() => state() === 'Stopped', 'Stop did not end with SearXNG stopped');

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
