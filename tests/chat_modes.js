// Inject as /test.js on a desktop-enabled scratch server with a fake model and its own empty saved_chats.
// Chat keeps Explain and Solve only (C7f). A chat saved in Chat's old Code mode reopens on the Code page;
// a chat that mixed modes reopens in Chat as Explain. The mixed chat is made-up data returned in place
// of the server's list and chat; the all-Code chat is a real one, saved through /api/ask's old Code mode.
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
  const onPage = () => document.getElementById('shell').dataset.page;   // other pages are visibility: hidden
  const MIXED = {
    id: 'f0f0f0f0f0f0f0f0', title: 'A made-up mixed chat', created: '2026-12-01T10:00:00', updated: '2026-12-01T10:05:00',
    library: {}, scope: {},
    turns: [
      {question: 'What is a stack?', mode: 'explain', answer: 'A made-up explanation.', sources: [],
       searched: {label: '', files: []}, asked: '2026-12-01T10:00:00'},
      {question: 'Fix my push function', mode: 'code', answer: 'A made-up fix.', code_filename: 'stack.py',
       asked: '2026-12-01T10:05:00'},
    ],
  };

  const codeAsks = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const request = new Request(input, init);
    const path = new URL(request.url).pathname;
    if (path === '/api/chat') {
      const body = await request.clone().json();
      if (body.id === MIXED.id) return new Response(JSON.stringify(structuredClone(MIXED)), {status: 200});
    }
    const response = await originalFetch.call(window, input, init);
    if (path === '/api/chats' && response.ok) {
      const out = await response.json();
      const summary = {id: MIXED.id, title: MIXED.title, library: {}, scope: {}, mode: 'code', questions: 2,
                       images: 0, created: MIXED.created, updated: MIXED.updated};
      return new Response(JSON.stringify({chats: [...out.chats, summary]}), {status: 200});
    }
    if (path === '/api/code-ask') codeAsks.push(await request.clone().json());
    return response;
  };

  try {
    await waitFor(() => !document.getElementById('send').disabled || document.getElementById('question'), 'The page did not start');
    // 1. Chat's Mode menu: Explain and Solve only, with no Agent workspace or code file attach.
    const modes = [...document.getElementById('mode').options].map(option => option.value);
    check(JSON.stringify(modes) === '["explain","solve"]', 'Chat still offers: ' + modes.join(', '));
    check(!document.getElementById('workspaceCard'), 'Chat still has the Agent workspace card');
    check(!document.getElementById('attachCode') && !document.getElementById('codeFile'),
          'Chat still offers "Attach a code file"');
    check(document.getElementById('attachImage') && document.getElementById('addFile'), 'Chat lost its other attach items');

    // 2. A real chat saved in Chat's old Code mode.
    await waitFor(() => document.getElementById('codeModel').value, 'The Code model never appeared');
    const saved = await (await originalFetch('/api/ask', {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Study-Token': token},
      body: JSON.stringify({question: 'An old Code-mode question', mode: 'code'})})).json();
    check(saved.chat && saved.chat.id, 'The old Code-mode chat was not saved: ' + JSON.stringify(saved).slice(0, 200));

    async function openRow(title) {
      document.getElementById('navChats').click();
      let row = null;
      await waitFor(() => (row = [...document.querySelectorAll('#chatList .chat-row')]
        .find(item => item.textContent.includes(title))), title + ' is not listed');
      row.querySelector('.chat-open').click();
    }

    // 3. The all-Code chat opens on the Code page, and the next answer joins it.
    await openRow('An old Code-mode question');
    const thread = document.getElementById('codeThread');
    await waitFor(() => onPage() === 'codePage' && thread.querySelector('.code-reopen'), 'The Code-mode chat did not open on Code');
    check(thread.querySelectorAll('.turn').length === 1, 'The Code-mode chat lost its answer');
    const form = document.getElementById('codeForm');
    const question = form.querySelector('textarea'), send = form.querySelector('button[type="submit"]');
    question.value = 'A follow-up on the Code page';
    question.dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => !send.disabled, 'Send stayed disabled');
    send.click();
    await waitFor(() => codeAsks.length === 1 && !question.disabled, 'Send did not complete');
    check(codeAsks[0].chat === saved.chat.id, 'The follow-up did not join the old chat');

    // 4. The mixed chat opens in Chat as Explain, with every answer and one line about Code.
    await openRow('A made-up mixed chat');
    await waitFor(() => onPage() === 'chatPage' && document.querySelectorAll('#thread .turn').length === 2,
                  'The mixed chat did not open in Chat');
    check(document.getElementById('mode').value === 'explain', 'The mixed chat is not set to Explain');
    await waitFor(() => document.getElementById('chatPage').textContent.includes('Code questions moved to the Code page.'),
                  'No line about the Code page');
    check(document.getElementById('thread').textContent.includes('stack.py'), 'The code file name is missing');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
