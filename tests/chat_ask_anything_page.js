// Ask anything in Chat: General continues there, Start fresh and saved memories hold, web search asks first,
// and a chat about notes sends no excerpts. Run at 1360x860 and 690x510 with
// docs/private/tools/run_shared_history_page.py (synthetic histories, fake model and fake SearXNG).
(async () => {
  const output = document.createElement('output');
  output.id = 'page-test-result';
  document.body.append(output);
  const byId = id => document.getElementById(id);
  let stage = 'SETUP';
  const check = (condition, message) => { if (!condition) throw new Error(message); };
  async function waitFor(predicate, message) {
    const deadline = performance.now() + 8000;
    while (!predicate()) {
      check(performance.now() < deadline, message + ' · ' + byId('message').textContent);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const post = async (path, data = {}) => {
    const response = await fetch(path, {method: 'POST', body: JSON.stringify(data),
      headers: {'Content-Type': 'application/json', 'X-Study-Token': document.querySelector('meta[name=study-token]').content}});
    check(response.ok, path + ' returned ' + response.status);
    return response.json();
  };
  const state = () => post('/test-retrieval');
  const shown = node => Boolean(node && node.checkVisibility({visibilityProperty: true}));
  const turns = () => [...byId('thread').querySelectorAll('.turn')];
  const rows = title => [...byId('chatList').querySelectorAll('.chat-row')]
    .filter(row => row.querySelector('.chat-open b').textContent === title);
  async function reopen(title, count) {
    byId('navDashboard').click();
    byId('navChats').click();
    await waitFor(() => rows(title).length, title + ' is not listed');
    rows(title)[0].querySelector('.chat-open').click();
    await waitFor(() => byId('shell').dataset.page === 'chatPage' && turns().length === count &&
      byId('chatTitle').textContent.includes(title), title + ' did not reopen with ' + count + ' turns');
  }
  function type(text) {
    byId('question').value = text;
    byId('question').dispatchEvent(new Event('input', {bubbles: true}));
  }
  async function send(text) {
    const count = turns().length;
    type(text);
    check(!byId('send').disabled, 'Send is off for: ' + text);
    byId('question').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await waitFor(() => turns().length === count + 1 && turns().at(-1).querySelector('.rate, .answer.error') &&
      !byId('question').disabled, 'No answer to: ' + text);
    check(!turns().at(-1).querySelector('.answer.error'), text + ' failed: ' + turns().at(-1).textContent);
    return state();
  }
  function pick(id, value) {
    byId(id).value = value;
    byId(id).dispatchEvent(new Event('change', {bubbles: true}));
  }
  const generalOnce = async () => (await post('/api/chats', {shared: true})).chats.filter(chat => chat.id === 'general').length === 1;
  const noOverflow = () => document.documentElement.scrollWidth <= innerWidth;

  try {
    await statusReady;
    if (sessionStorage.getItem('reloaded')) {
      stage = 'RELOAD';
      await reopen('General', 5);
      check(rows('General').length === 1 && await generalOnce(), 'General is not listed once after a reload');
      check(byId('thread').querySelectorAll('.general-fresh-marker').length === 2, 'A Start fresh marker was lost');
      check(turns().at(-1).querySelector('.web-sources'), 'The saved web sources are not shown');
      check((await state()).model_changes.length === 0, 'A model was loaded or ejected');
      output.textContent = 'PASS';
      return;
    }
    const before = await state();

    stage = 'EXPECTED FAILURE';
    await reopen('General', 2);
    type('Continue the discussion.');
    check(byId('mode').value === 'general' && !byId('send').disabled, 'General should be ready to continue in Chat');

    stage = 'CONTINUE';
    check(byId('library').disabled && byId('stripScope').textContent === 'Notes not searched', 'Chat still looks set to search notes');
    let now = await send('Continue the discussion.');
    check(now.sent.includes('AFTER-FRESH-FIXTURE') && !now.sent.includes('BEFORE-FRESH-FIXTURE'), 'The old boundary was not kept');
    check(now.sent.includes('SAVED-MEMORY-FIXTURE'), 'Saved memories were not sent');
    check(await generalOnce(), 'General is not listed once after a reply');

    stage = 'START FRESH';
    byId('chatOptions').click();
    await waitFor(() => shown(byId('chatFresh')) && !byId('chatFresh').disabled, 'Start fresh is not available');
    byId('chatFresh').click();
    await waitFor(() => byId('thread').querySelectorAll('.general-fresh-marker').length === 2 && !byId('question').disabled, 'No new marker');
    check(turns().length === 3 && turns().every(shown), 'Earlier turns disappeared');
    now = await send('A question after starting fresh.');
    check(!now.sent.includes('AFTER-FRESH-FIXTURE') && !now.sent.includes('Continue the discussion.'), 'Earlier turns were sent');
    check(now.sent.includes('SAVED-MEMORY-FIXTURE'), 'Start fresh dropped saved memories');

    stage = 'WEB';
    check(!shown(byId('chatWebToggle')), 'Web search shows before it is set up');
    const info = await post('/api/web-search');
    await post('/api/web-search-setup', {download: info.image.name});
    byId('navDashboard').click();
    byId('navChat').click();
    await waitFor(() => shown(byId('chatWebToggle')) && byId('chatWeb').checked, 'Web search did not appear');
    check(noOverflow(), 'The page scrolls sideways with web search shown');
    const answers = now.answers;
    type('What is new?');
    byId('send').click();
    await waitFor(() => shown(byId('chatWebAsk')) && !byId('question').disabled, 'The phrase was not shown for approval');
    check(document.activeElement === byId('chatWebPhrase') && byId('send').disabled, 'The phrase card does not hold the question');
    check((await state()).answers === answers && turns().length === 4, 'It answered before approval');
    byId('chatWebGo').click();
    await waitFor(() => turns().length === 5 && turns()[4].querySelector('.web-sources') && !byId('question').disabled, 'No web sources');
    check(turns()[4].querySelector('.answer .citation')?.textContent === '[W1]' && byId('question').value === '', 'The web answer is not marked');
    turns()[4].querySelectorAll('.web-sources li button')[1].click();
    let addresses = [];
    for (let tries = 0; tries < 100 && !addresses.length; tries++) {
      addresses = (await post('/test-opened')).opened;
      await new Promise(resolve => setTimeout(resolve, 25));
    }
    check(addresses[0] === 'https://example.org/notes', 'The wrong web source opened: ' + addresses);
    byId('chatWeb').click();

    stage = 'NOTES CHAT';
    await reopen('Synthetic grounded chat', 1);
    check(byId('mode').value === 'explain', 'The notes chat did not reopen as Explain');
    pick('mode', 'general');
    await waitFor(() => shown(byId('chatWebToggle')), 'Web search is missing');
    if (byId('chatWeb').checked) byId('chatWeb').click();
    now = await send('Explain this in simple terms.');
    check(now.searches === before.searches, 'Ask anything searched the notes');
    check(!now.sent.includes('NOTE-FIXTURE') && !now.sent.includes('Cells use energy'), 'Library text was sent');
    pick('mode', 'explain');
    check(shown(byId('filesLine')) && byId('filesLine').textContent.includes('Searching only approved.md'), 'The file selection was lost');
    now = await send('What does the note say about energy?');
    check(now.searches > before.searches && now.sent.includes('APPROVED-NOTE-FIXTURE') && !now.sent.includes('UNSELECTED-NOTE-FIXTURE'),
          'Back on Explain, the search was wrong');
    const saved = await post('/api/chat', {id: 'f17e000000000001'});
    check(saved.turns.length === 3 && saved.scope.files.length === 1, 'The notes chat lost its turns or file choice');

    stage = 'NEW CHAT';
    byId('new').click();
    pick('mode', 'general');
    check(byId('deckTitle').textContent === 'Ask anything' && !shown(document.querySelector('.deck-pipe')), 'The start screen still describes notes');
    await send('A brand new question');
    await reopen('A brand new question', 1);
    check(byId('mode').value === 'general' && !/isn.t indexed anymore/.test(byId('chatPage').textContent), 'It reopened wrongly');
    pick('mode', 'explain');
    pick('library', 'all');
    check(turns().length === 1, 'Choosing what to search cleared the conversation');

    stage = 'MEMORY';
    byId('chatOptions').click();
    byId('chatMemory').click();
    await waitFor(() => shown(byId('generalMemoryList')) && byId('generalMemoryList').textContent.includes('SAVED-MEMORY-FIXTURE'),
      'Saved memories did not open from Chat');
    const box = byId('generalMemoryDialog').getBoundingClientRect();
    check(box.width > 200 && box.top >= 0 && box.bottom <= innerHeight + 1, 'The memory window is cut off');
    byId('generalMemoryDone').click();
    await waitFor(() => document.activeElement === byId('chatOptions'), 'Focus did not return to Chat');
    check(noOverflow(), 'The page scrolls sideways');

    stage = 'GENERAL PAGE';
    byId('navGeneral').click();
    await waitFor(() => byId('generalThread').querySelectorAll('.turn').length === 2, 'The General page lost its turns');
    const key = 'general_history/transcript.json';
    check((await state()).files[key] === before.files[key], 'The original General transcript changed');
    sessionStorage.setItem('reloaded', '1');
    location.reload();
  } catch (error) {
    output.textContent = 'FAIL [' + stage + '] ' + error.message;
  }
})();
