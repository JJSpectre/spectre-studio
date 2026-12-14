// Web search W6: General's Web search checkbox, the search-phrase card, web sources and the problem card.
// Run with the scratch server, its fake model, fake docker command and fake SearXNG
// (docs/private/tools/run_page_test.py), at 1360x860 and 690x510.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);
  const token = document.querySelector('meta[name="study-token"]').content;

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

  async function post(path, body = {}) {
    const response = await fetch(path, {method: 'POST', body: JSON.stringify(body),
      headers: {'Content-Type': 'application/json', 'X-Study-Token': token}});
    return response.json();
  }

  const $ = id => document.getElementById(id);
  const shown = node => node && !node.hidden && node.getClientRects().length > 0;
  const question = () => $('generalQuestion');

  async function send(text) {
    question().value = text;
    question().dispatchEvent(new Event('input', {bubbles: true}));
    question().dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
  }

  try {
    // Off on the Engine page: General has no Web search checkbox.
    $('navGeneral').click();
    await waitFor(() => !question().disabled, 'General did not load');
    check(!shown($('generalWebToggle')), 'Web search shows before it is allowed');

    // Once SearXNG is set up, web search is on by default and asks nothing: the answer shows its sources.
    const info = await post('/api/web-search');
    check(info.settings.allowed && !info.settings.ask_first, 'Web search should be on by default without asking');
    await post('/api/web-search-setup', {download: info.image.name});
    $('navDashboard').click();
    $('navGeneral').click();
    await waitFor(() => shown($('generalWebToggle')), 'Web search did not appear once set up');
    check($('generalWeb').checked, 'Web search should start ticked');
    await send('What is new in Python today?');
    await waitFor(() => document.querySelector('#generalThread .web-sources'), 'The automatic search showed no sources');
    check(!$('generalWebAsk'), 'An automatic search asked first');

    // With "Ask before each search", the proposed phrase waits for approval.
    await post('/api/web-search-settings', {allowed: true, ask_first: true});
    await send('What changed in the newest Python?');
    await waitFor(() => shown($('generalWebAsk')), 'The search-phrase card did not appear');
    const phrase = $('generalWebPhrase');
    check(phrase.value === 'python newest release changes', 'Unexpected proposed phrase: ' + phrase.value);
    check(document.activeElement === phrase, 'The phrase box should have focus');
    check($('generalSend').disabled, 'Send should wait while the phrase card is open');
    check($('generalWebAsk').textContent.includes('stay on this PC'), 'The card does not say what stays here');

    phrase.value = 'python whats new';
    $('generalWebGo').click();
    await waitFor(() => document.querySelectorAll('#generalThread .web-sources').length === 2,
      'No web sources after searching');
    check(!$('generalWebAsk'), 'The phrase card stayed after searching');
    const turn = [...document.querySelectorAll('#generalThread .web-sources')].at(-1).closest('.turn');
    check(turn.querySelectorAll('.web-sources li').length === 2, 'Expected two web sources');
    check(turn.querySelector('.web-sources').textContent.includes('python whats new'), 'The searched phrase is not shown');
    const chips = [...turn.querySelectorAll('.answer .citation')].map(node => node.textContent);
    check(chips.includes('[W1]') && chips.includes('[W2]'), 'Web citations are not marked: ' + chips);
    const labels = [...turn.querySelectorAll('.answer .web-src')].map(node => node.textContent);
    check(labels.includes('From the web') && labels.includes('General knowledge'), 'Paragraph labels are missing');
    check(!turn.querySelector('.answer').textContent.includes('From the web:'), 'The raw label text is still there');
    check(question().value === '', 'The question was not cleared after the answer');

    // Open in browser asks the server for a saved source by its position.
    turn.querySelectorAll('.web-sources li button')[1].click();
    await waitFor(() => !$('generalStatus').classList.contains('error'), 'Open in browser failed');
    let opened = [];
    for (let tries = 0; tries < 200 && !opened.length; tries++) {
      opened = (await post('/test-opened')).opened;
      if (!opened.length) await new Promise(resolve => setTimeout(resolve, 25));
    }
    check(opened[0] === 'https://example.org/notes', 'Open in browser asked for the wrong address: ' + opened);

    // Don't search: the same question is answered without the web.
    const before = document.querySelectorAll('#generalThread .turn').length;
    await send('Another question for the web');
    await waitFor(() => shown($('generalWebAsk')), 'The phrase card did not appear the second time');
    $('generalWebSkip').click();
    await waitFor(() => document.querySelectorAll('#generalThread .turn').length === before + 1,
      'Don’t search did not answer');
    const plain = [...document.querySelectorAll('#generalThread .turn')].at(-1);
    check(!plain.querySelector('.web-sources'), 'Don’t search still shows web sources');

    // Think harder goes through the phrase card: the approved search is still asked with harder (2026-12-14).
    const asked = [], originalFetch = window.fetch;
    window.fetch = async function (input, init) {
      const request = new Request(input, init);
      if (new URL(request.url).pathname === '/api/general-ask') asked.push(await request.clone().json());
      return originalFetch.call(window, input, init);
    };
    try {
      $('generalThinkHarder').click();
      await send('A hard question for the web');
      await waitFor(() => shown($('generalWebAsk')), 'The phrase card did not appear for Think harder');
      $('generalWebGo').click();
      await waitFor(() => document.querySelectorAll('#generalThread .turn').length === before + 2,
        'The Think harder search did not answer');
      check(asked.length === 2 && asked[0].harder === true && asked[1].harder === true && asked[1].phrase,
        'Think harder was dropped at the phrase step: ' + JSON.stringify(asked));
    } finally {
      window.fetch = originalFetch;
    }

    // SearXNG can't start: the problem card offers to answer without web search.
    await post('/test-web-down');
    await send('A question while Docker is down');
    await waitFor(() => shown($('generalWebAsk')), 'The phrase card did not appear the third time');
    $('generalWebGo').click();
    await waitFor(() => shown($('generalWebProblem')), 'The problem card did not appear');
    check($('generalWebProblem').textContent.includes('Docker Desktop'), 'The problem card does not explain');
    check(question().value === 'A question while Docker is down', 'The question was lost');
    $('generalWebWithout').click();
    await waitFor(() => !$('generalWebProblem') &&
      document.querySelectorAll('#generalThread .turn').length === before + 3, 'Answering without web failed');

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
