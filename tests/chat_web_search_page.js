// Web search in Chat's Ask anything (W6, from the old General page): the Web search checkbox, the search-phrase card, web sources and the problem card.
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
  const question = () => $('question');

  async function send(text) {
    await waitFor(() => !question().disabled, 'Chat is still busy before: ' + text);
    question().value = text;
    question().dispatchEvent(new Event('input', {bubbles: true}));
    question().dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
  }

  try {
    // Not set up yet: Chat has no Web search checkbox.
    $('navChat').click();
    await waitFor(() => !question().disabled, 'Chat did not load');
    check(!shown($('chatWebToggle')), 'Web search shows before it is allowed');

    // Once SearXNG is set up, web search is offered and starts ticked.
    const info = await post('/api/web-search');
    await post('/api/web-search-setup', {download: info.image.name});
    $('navDashboard').click();
    $('navChat').click();
    await waitFor(() => shown($('chatWebToggle')), 'Web search did not appear once set up');
    check($('chatWeb').checked, 'Web search should start ticked');

    // The model decides on its own: the search runs and the answer lists its sources, with no card.
    await send('What changed in Python this week?');
    await waitFor(() => document.querySelectorAll('#thread .web-sources').length === 1 && !question().disabled,
      'Chat did not search the web on its own');
    check(!$('chatWebAsk'), 'The phrase card appeared although asking first is off');

    // Ask before each search (Engine page): the proposed phrase waits for approval.
    await post('/api/web-search-settings', {allowed: true, ask_first: true});
    await send('What changed in the newest Python?');
    await waitFor(() => shown($('chatWebAsk')), 'The search-phrase card did not appear');
    const phrase = $('chatWebPhrase');
    check(phrase.value === 'python newest release changes', 'Unexpected proposed phrase: ' + phrase.value);
    check(document.activeElement === phrase, 'The phrase box should have focus');
    check($('send').disabled, 'Send should wait while the phrase card is open');
    check($('chatWebAsk').textContent.includes('stay on this PC'), 'The card does not say what stays here');

    phrase.value = 'python whats new';
    $('chatWebGo').click();
    await waitFor(() => document.querySelectorAll('#thread .web-sources').length === 2,
      'No web sources after searching');
    check(!$('chatWebAsk'), 'The phrase card stayed after searching');
    const turn = [...document.querySelectorAll('#thread .web-sources')].at(-1).closest('.turn');
    check(turn.querySelectorAll('.web-sources li').length === 2, 'Expected two web sources');
    check(turn.querySelector('.web-sources').textContent.includes('python whats new'), 'The searched phrase is not shown');
    const chips = [...turn.querySelectorAll('.answer .citation')].map(node => node.textContent);
    check(chips.includes('[W1]') && chips.includes('[W2]'), 'Web citations are not marked: ' + chips);
    const labels = [...turn.querySelectorAll('.answer .web-src')].map(node => node.textContent);
    check(labels.includes('From the web') && labels.includes('General knowledge'), 'Paragraph labels are missing');
    check(!turn.querySelector('.answer').textContent.includes('From the web:'), 'The raw label text is still there');
    check(question().value === '', 'The question was not cleared after the answer');
    await waitFor(() => !question().disabled, 'Chat stayed busy after the answer');

    // Open in browser asks the server for a saved source by its position.
    turn.querySelectorAll('.web-sources li button')[1].click();
    await waitFor(() => !$('message').classList.contains('error'), 'Open in browser failed');
    let opened = [];
    for (let tries = 0; tries < 200 && !opened.length; tries++) {
      opened = (await post('/test-opened')).opened;
      if (!opened.length) await new Promise(resolve => setTimeout(resolve, 25));
    }
    check(opened[0] === 'https://example.org/notes', 'Open in browser asked for the wrong address: ' + opened);

    // Don't search: the same question is answered without the web.
    const before = document.querySelectorAll('#thread .turn .rate').length;
    await send('Another question for the web');
    await waitFor(() => shown($('chatWebAsk')), 'The phrase card did not appear the second time');
    $('chatWebSkip').click();
    await waitFor(() => document.querySelectorAll('#thread .turn .rate').length === before + 1,
      'Don’t search did not answer');
    const plain = [...document.querySelectorAll('#thread .turn')].at(-1);
    check(!plain.querySelector('.web-sources'), 'Don’t search still shows web sources');

    // Think harder goes through the phrase card: the approved search is still asked with harder (2026-12-14).
    const asked = [], originalFetch = window.fetch;
    window.fetch = async function (input, init) {
      const request = new Request(input, init);
      if (new URL(request.url).pathname === '/api/ask') asked.push(await request.clone().json());
      return originalFetch.call(window, input, init);
    };
    try {
      $('thinkHarder').click();
      await send('A hard question for the web');
      await waitFor(() => shown($('chatWebAsk')), 'The phrase card did not appear for Think harder');
      $('chatWebGo').click();
      await waitFor(() => document.querySelectorAll('#thread .turn .rate').length === before + 2,
        'The Think harder search did not answer');
      check(asked.length === 2 && asked[0].harder === true && asked[1].harder === true && asked[1].phrase,
        'Think harder was dropped at the phrase step: ' + JSON.stringify(asked));
    } finally {
      window.fetch = originalFetch;
    }

    // SearXNG can't start: the problem card offers to answer without web search.
    await post('/test-web-down');
    await send('A question while Docker is down');
    await waitFor(() => shown($('chatWebAsk')), 'The phrase card did not appear the third time');
    $('chatWebGo').click();
    await waitFor(() => shown($('chatWebProblem')), 'The problem card did not appear');
    check($('chatWebProblem').textContent.includes('Docker Desktop'), 'The problem card does not explain');
    check(question().value === 'A question while Docker is down', 'The question was lost');
    $('chatWebWithout').click();
    await waitFor(() => !$('chatWebProblem') &&
      document.querySelectorAll('#thread .turn .rate').length === before + 3, 'Answering without web failed');

    // Not asking first, a search that can't run never stops the answer, and the answer says so.
    await post('/api/web-search-settings', {allowed: true, ask_first: false});
    await send('Another question while Docker is down');
    await waitFor(() => document.querySelectorAll('#thread .turn .rate').length === before + 4, 'No answer without the web');
    const offline = [...document.querySelectorAll('#thread .turn')].at(-1);
    check([...offline.querySelectorAll('.foot')].some(node => node.textContent.startsWith('Answered without the web.')),
      'The answer does not say the web search failed');
    check(!$('chatWebProblem') && !offline.querySelector('.web-sources'), 'A failed automatic search shows a card or sources');

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
