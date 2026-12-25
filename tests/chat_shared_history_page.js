// Shared history: General is listed once and reopens in Chat; a saved Chat keeps its ID, citation and files.
// Run on the scratch server with shared_history_fixture.py. Nothing here asks a model anything.
(async () => {
  const output = document.createElement('output');
  output.id = 'page-test-result';
  document.body.append(output);
  const CHAT = 'f17e000000000001', CHAT_TITLE = 'Synthetic grounded chat';
  const byId = id => document.getElementById(id);
  const evidence = {viewport: [innerWidth, innerHeight]}, opened = [];
  let stage = 'SETUP';
  const check = (condition, message) => { if (!condition) throw new Error(message); };
  async function waitFor(predicate, message) {
    const deadline = performance.now() + 8000;
    while (!predicate()) {
      check(performance.now() < deadline, message);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const realFetch = window.fetch;
  let listings = 0;
  window.fetch = async (input, init) => {
    const request = new Request(input, init), path = new URL(request.url).pathname;
    if (path === '/api/chat') opened.push((await request.clone().json()).id);
    const response = await realFetch.call(window, input, init);
    if (path === '/api/chats') { await response.clone().text(); setTimeout(() => listings++, 50); }
    return response;
  };
  const post = async (path, data = {}) => {
    const response = await realFetch.call(window, path, {method: 'POST', body: JSON.stringify(data),
      headers: {'Content-Type': 'application/json', 'X-Study-Token': document.querySelector('meta[name=study-token]').content}});
    check(response.ok, path + ' returned ' + response.status);
    return response.json();
  };
  const rows = title => [...byId('chatList').querySelectorAll('.chat-row')]
    .filter(row => row.querySelector('.chat-open b').textContent === title);
  async function openHistory() {
    const before = listings;
    byId('navChats').click();
    await waitFor(() => listings > before && rows(CHAT_TITLE).length, 'Saved chats did not load');
  }
  const questions = root => [...byId(root).querySelectorAll('.turn .bubble')].map(node => node.textContent.trim());
  async function reopen(title, id, count) {
    const before = opened.length;
    rows(title)[0].querySelector('.chat-open').click();
    await waitFor(() => opened.length > before && byId('shell').dataset.page === 'chatPage' &&
      questions('thread').length === count, title + ' did not reopen in Chat');
    check(opened.at(-1) === id, title + ' reopened under ' + opened.at(-1));
  }

  try {
    await statusReady;
    const before = await post('/test-retrieval');
    const shared = (await post('/api/chats', {shared: true})).chats.map(chat => chat.id);
    evidence.backendShared = shared;
    check(shared.filter(id => id === 'general').length === 1 && shared.length === 2, 'The backend did not list General once');

    stage = 'CONTROL';
    await openHistory();
    check(rows(CHAT_TITLE).length === 1, 'The saved Chat is not listed once');
    await reopen(CHAT_TITLE, CHAT, 1);
    byId('thread').querySelector('.answer button.citation').click();
    const source = byId('thread').querySelector('details.source');
    check(source.open && source.querySelector('.excerpt').textContent.includes('APPROVED-NOTE-FIXTURE'), 'Citation [1] lost its excerpt');
    check(!byId('filesLine').hidden && byId('filesLine').textContent.includes('Searching only approved.md'), 'The file selection was lost');
    evidence.controls = 'PASS';

    stage = 'EXPECTED FAILURE';
    await openHistory();
    evidence.listed = [...byId('chatList').querySelectorAll('.chat-open b')].map(node => node.textContent);
    check(rows('General').length === 1, 'Shared history should list General exactly once; found ' + rows('General').length);

    stage = 'AFTER WIRING';
    for (let pass = 1; pass <= 2; pass++) {
      await reopen('General', 'general', 2);
      const shown = questions('thread');
      check(shown[0].includes('BEFORE-FRESH-FIXTURE') && shown[1].includes('AFTER-FRESH-FIXTURE'), 'General lost a turn');
      check(!/isn.t indexed anymore/.test(byId('chatPage').textContent), 'General shows a false "isn\u2019t indexed anymore" warning');
      const marks = [...byId('thread').querySelectorAll('.turn,.general-fresh-marker')].map(node => node.classList.contains('turn'));
      check(JSON.stringify(marks) === '[true,false,true]', 'The Start fresh marker is not between the turns: ' + marks);
      check(!byId('chatTitle').querySelector('button'), 'General offers Rename');
      byId('question').value = 'A draft';
      byId('question').dispatchEvent(new Event('input', {bubbles: true}));
      check(byId('send').disabled, 'Send is on before General can be continued here');
      await openHistory();
      check(!rows('General')[0].querySelector('.menu-button') && rows(CHAT_TITLE)[0].querySelector('.menu-button'), 'The row menus are wrong');
      check(rows('General').length === 1, 'After reopening, General is listed ' + rows('General').length + ' times');
    }
    await reopen(CHAT_TITLE, CHAT, 1);
    check(!byId('thread').querySelector('.general-fresh-marker'), 'The marker stayed in another chat');
    byId('navGeneral').click();
    await waitFor(() => questions('generalThread').length === 2, 'The existing General page lost its turns');
    const after = await post('/test-retrieval');
    check(JSON.stringify(after) === JSON.stringify(before), 'Reopening changed files, searched or called a model');
    output.textContent = 'PASS\n' + JSON.stringify(evidence);
  } catch (error) {
    try { evidence.state = await post('/test-retrieval'); } catch (_) {}
    output.textContent = 'FAIL [' + stage + '] ' + error.message + '\n' + JSON.stringify(evidence);
  } finally { window.fetch = realFetch; }
})();
