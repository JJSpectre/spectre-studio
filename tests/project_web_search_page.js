// Web search P2: a project's Web search checkbox, the search-phrase card, web sources and the problem card.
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
  const question = () => $('projectQuestion');
  const turns = () => document.querySelectorAll('#projectThread .turn');

  async function send(text) {
    question().value = text;
    question().dispatchEvent(new Event('input', {bubbles: true}));
    question().dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
  }

  async function openProject(project) {
    $('navDashboard').click();
    $('navProjects').click();
    const button = '#projectsList button[data-project-id="' + project.id + '"]';
    await waitFor(() => document.querySelector(button + ':enabled'), 'The project did not appear');
    document.querySelector(button).click();
    await waitFor(() => !question().disabled, 'The project did not open');
  }

  try {
    const {project} = await post('/api/project-create', {name: 'Lab Report'});
    await openProject(project);
    check(!shown($('projectWebToggle')), 'Web search shows before it is allowed');

    const info = await post('/api/web-search');
    await post('/api/web-search-setup', {download: info.image.name});
    await post('/api/web-search-settings', {allowed: true, ask_first: true});
    await openProject(project);
    await waitFor(() => shown($('projectWebToggle')), 'Web search did not appear once allowed');
    check(!$('projectWeb').checked, 'Web search should start unchecked');

    // Ask with web search: the phrase waits for approval, then the answer shows its web sources.
    $('projectWeb').click();
    await send('What changed in the newest Python?');
    await waitFor(() => shown($('projectWebAsk')), 'The search-phrase card did not appear');
    check($('projectWebPhrase').value === 'python newest release changes', 'Unexpected phrase');
    check(document.activeElement === $('projectWebPhrase'), 'The phrase box should have focus');
    check($('projectSend').disabled, 'Send should wait while the phrase card is open');
    $('projectWebGo').click();
    await waitFor(() => document.querySelector('#projectThread .web-sources'), 'No web sources after searching');
    check(!$('projectWebAsk'), 'The phrase card stayed after searching');
    const turn = document.querySelector('#projectThread .web-sources').closest('.turn');
    check(turn.querySelectorAll('.web-sources li').length === 2, 'Expected two web sources');
    const chips = [...turn.querySelectorAll('.answer .citation')].map(node => node.textContent);
    check(chips.includes('[W1]') && chips.includes('[W2]'), 'Web citations are not marked: ' + chips);
    check(turn.querySelector('.project-file-save'), 'Save as file is missing from a web reply');
    check(question().value === '', 'The question was not cleared after the answer');

    turn.querySelectorAll('.web-sources li button')[1].click();
    let opened = [];
    for (let tries = 0; tries < 200 && !opened.length; tries++) {
      opened = (await post('/test-opened')).opened;
      if (!opened.length) await new Promise(resolve => setTimeout(resolve, 25));
    }
    check(opened[0] === 'https://example.org/notes', 'Open in browser asked for the wrong address: ' + opened);

    // Reopening the project shows the saved web sources again.
    await openProject(project);
    await waitFor(() => document.querySelector('#projectThread .web-sources li'), 'Saved web sources did not reload');

    // Don't search answers the same question without the web.
    const before = turns().length;
    await send('Another question');
    await waitFor(() => shown($('projectWebAsk')), 'The phrase card did not appear the second time');
    $('projectWebSkip').click();
    await waitFor(() => turns().length === before + 1, 'Don’t search did not answer');
    check(![...turns()].at(-1).querySelector('.web-sources'), 'Don’t search still shows web sources');

    // SearXNG can't start: the problem card offers to answer without web search.
    await post('/test-web-down');
    await send('A question while Docker is down');
    await waitFor(() => shown($('projectWebAsk')), 'The phrase card did not appear the third time');
    $('projectWebGo').click();
    await waitFor(() => shown($('projectWebProblem')), 'The problem card did not appear');
    check(question().value === 'A question while Docker is down', 'The question was lost');
    $('projectWebWithout').click();
    await waitFor(() => !$('projectWebProblem') && turns().length === before + 2, 'Answering without web failed');

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
