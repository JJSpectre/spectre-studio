// Web search P4: the Code page's Web search checkbox, the search-phrase card, web sources, the problem card,
// and web sources in a reopened Code chat. Run with the scratch server, its fake model, fake docker command and
// fake SearXNG (docs/private/tools/run_page_test.py), at 1360x860 and 690x510.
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
  const question = () => $('codeQuestion');
  const turns = () => document.querySelectorAll('#codeThread .turn');
  const send = text => {
    question().value = text;
    question().dispatchEvent(new Event('input', {bubbles: true}));
    question().dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
  };

  try {
    $('navCode').click();
    await waitFor(() => !question().disabled, 'Code did not load');
    check(!shown($('codeWebToggle')), 'Web search shows before it is allowed');

    const info = await post('/api/web-search');
    await post('/api/web-search-setup', {download: info.image.name});
    await post('/api/web-search-settings', {allowed: true, ask_first: true});
    $('navDashboard').click();
    $('navCode').click();
    await waitFor(() => shown($('codeWebToggle')), 'Web search did not appear once allowed');
    check(!$('codeWeb').checked, 'Web search should start unchecked');

    // Ask with web search: no turn shows until the phrase is approved, then the answer shows its sources.
    $('codeWeb').click();
    send('What changed in the newest Python?');
    await waitFor(() => shown($('codeWebAsk')), 'The search-phrase card did not appear');
    check(turns().length === 0, 'A turn shows before the phrase is approved');
    check($('codeWebPhrase').value === 'python newest release changes', 'Unexpected phrase');
    check(document.activeElement === $('codeWebPhrase'), 'The phrase box should have focus');
    check(document.querySelector('#codeForm .send').disabled, 'Send should wait while the phrase card is open');
    $('codeWebGo').click();
    await waitFor(() => document.querySelector('#codeThread .web-sources'), 'No web sources after searching');
    check(!$('codeWebAsk') && turns().length === 1, 'Expected one answer and no phrase card');
    const turn = turns()[0];
    const chips = [...turn.querySelectorAll('.answer .citation')].map(node => node.textContent);
    check(chips.includes('[W1]') && chips.includes('[W2]'), 'Web citations are not marked: ' + chips);
    check(question().value === '', 'The question was not cleared after the answer');

    turn.querySelectorAll('.web-sources li button')[1].click();
    let opened = [];
    for (let tries = 0; tries < 200 && !opened.length; tries++) {
      opened = (await post('/test-opened')).opened;
      if (!opened.length) await new Promise(resolve => setTimeout(resolve, 25));
    }
    check(opened[0] === 'https://example.org/notes', 'Open in browser asked for the wrong address: ' + opened);

    // Don't search answers without the web, in the same chat.
    send('Another question');
    await waitFor(() => shown($('codeWebAsk')), 'The phrase card did not appear the second time');
    $('codeWebSkip').click();
    // A Code turn shows while it waits, so wait for its answer.
    const answered = count => turns().length === count && turns()[count - 1].textContent.includes('A made-up answer.');
    await waitFor(() => answered(2), 'Don’t search did not answer');
    check(!turns()[1].querySelector('.web-sources'), 'Don’t search still shows web sources');

    // SearXNG can't start: the problem card offers to answer without web search.
    await post('/test-web-down');
    send('A question while Docker is down');
    await waitFor(() => shown($('codeWebAsk')), 'The phrase card did not appear the third time');
    $('codeWebGo').click();
    await waitFor(() => shown($('codeWebProblem')), 'The problem card did not appear');
    check(turns().length === 2, 'A failed search left a turn behind');
    check(question().value === 'A question while Docker is down', 'The question was lost');
    $('codeWebWithout').click();
    await waitFor(() => !$('codeWebProblem') && answered(3), 'Answering without web failed');

    // The saved chat reopens with its web sources.
    $('navChats').click();
    await waitFor(() => document.querySelector('#chatList .chat-open'), 'The saved Code chat is not listed');
    document.querySelector('#chatList .chat-open').click();
    await waitFor(() => document.querySelector('#codeThread .code-reopen'), 'The chat did not reopen');
    const reopened = document.querySelector('#codeThread .web-sources');
    check(reopened && reopened.querySelectorAll('li').length === 2, 'The reopened chat lost its web sources');
    check(reopened.closest('.turn').querySelector('.answer .citation'), 'The reopened answer lost its [W1] chips');

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
