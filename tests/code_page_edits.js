// Inject as /test.js on a desktop-enabled scratch server with a fake model, its own saved_chats and
// code_backups, and a made-up folder holding big.py. Asked to "propose an edit", the fake model proposes
// changing line 10 of big.py. Ask before editing (C8): the card, Reject, Apply, Undo, and the saved chat.
// The file's contents are checked through the page's own read-only preview request.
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
  const asks = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const request = new Request(input, init);
    if (new URL(request.url).pathname === '/api/code-ask') asks.push(await request.clone().json());
    return originalFetch.call(window, input, init);
  };
  const call = async (path, body) => (await originalFetch('/api/' + path, {method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Study-Token': token}, body: JSON.stringify(body)})).json();

  try {
    document.getElementById('navCode').click();
    const page = document.getElementById('codePage');
    const question = document.getElementById('codeQuestion');
    const send = page.querySelector('#codeForm button[type="submit"]');
    const permission = document.getElementById('codePermission');
    const pick = document.getElementById('codeWorkspacePick');
    await waitFor(() => document.getElementById('codeModel').value && !pick.disabled, 'The page did not start');

    // 1. Ask before editing is unavailable until a folder is chosen.
    check(permission.options[1].disabled, 'Ask before editing was available without a folder');
    pick.click();
    await waitFor(() => !document.getElementById('codeTree').hidden, 'The folder was not chosen');
    check(!permission.options[1].disabled && permission.options[1].textContent === 'Ask before editing',
          'Ask before editing did not become available: ' + permission.options[1].textContent);
    check(!permission.options[2].disabled, 'Ask before running (C9) did not become available with the folder');
    check(permission.value === 'read', 'A new folder did not start in Read-only');

    async function ask(text) {
      const before = asks.length;
      question.value = text;
      question.dispatchEvent(new Event('input', {bubbles: true}));
      await waitFor(() => !send.disabled, 'Send stayed disabled');
      send.click();
      await waitFor(() => asks.length > before && !question.disabled, 'Send did not complete');
      return [...document.querySelectorAll('#codeThread .turn')].at(-1);
    }

    // 2. In Read-only the same request proposes nothing.
    let turn = await ask('Please propose an edit to line 10.');
    check(asks.at(-1).permission === 'read' || asks.at(-1).permission === undefined, 'Read-only sent another level');
    check(!turn.querySelector('.proposal'), 'Read-only showed a proposal');

    // 3. Ask before editing: a card with the diff, Reject and Apply. Nothing is written yet.
    permission.value = 'edit';
    permission.dispatchEvent(new Event('change', {bubbles: true}));
    check(document.getElementById('codeActivity').textContent.includes('Ask before editing'),
          'The Activity column still describes Read-only');
    turn = await ask('Please propose an edit to line 10.');
    check(asks.at(-1).permission === 'edit', 'The question did not ask for edits');
    const card = turn.querySelector('.proposal');
    check(card, 'No proposal card');
    check(card.textContent.includes('big.py') && card.textContent.includes('Line 10'), 'The card does not name the file and line');
    check(card.querySelector('.del')?.textContent.includes('abcdefghijklmnopqrst') &&
          card.querySelector('.add')?.textContent.includes('changed by the page test'), 'The diff is missing');
    const button = name => [...card.querySelectorAll('button')].find(item => item.textContent.trim() === name);
    check(button('Apply edit') && button('Reject'), 'The card needs Apply edit and Reject');
    const line10 = async () => (await call('workspace-preview', {workspace_id: asks.at(-1).workspace_id,
      path: 'big.py', start_line: 1})).lines?.[9] ?? '';
    check((await line10()).includes('abcdefghijklmnopqrst'), 'The file changed before Apply');
    check([...document.querySelectorAll('#codeActivityBody li')].some(item => item.textContent.includes('Proposed an edit to big.py')),
          'The Activity column does not list the proposal');

    // 4. Apply writes it; Undo puts it back.
    button('Apply edit').click();
    await waitFor(() => card.textContent.includes('Applied'), 'Apply did not finish: ' + card.textContent.slice(-160));
    check((await line10()).includes('changed by the page test'), 'Apply did not change the file');
    check(card.textContent.includes('backup'), 'The card does not mention the backup');
    check(!button('Apply edit'), 'Apply is still offered');
    button('Undo').click();
    await waitFor(() => card.textContent.includes('Undone'), 'Undo did not finish');
    check((await line10()).includes('abcdefghijklmnopqrst'), 'Undo did not restore the file');

    // 5. A second proposal can be rejected; the file stays the same.
    turn = await ask('Please propose an edit to line 10 again.');
    const second = turn.querySelector('.proposal');
    [...second.querySelectorAll('button')].find(item => item.textContent.trim() === 'Reject').click();
    await waitFor(() => second.textContent.includes('Rejected'), 'Reject did not finish');
    check(![...second.querySelectorAll('button')].some(item => item.textContent.trim() === 'Apply edit'), 'Apply stayed after Reject');
    check((await line10()).includes('abcdefghijklmnopqrst'), 'Reject changed the file');

    // 6. The saved chat keeps each outcome without the diff, and a reopened chat shows it without buttons.
    const saved = await call('chat', {id: asks.at(-1).chat});
    const outcomes = saved.turns.flatMap(item => item.proposals || []).map(item => item.state);
    check(JSON.stringify(outcomes) === '["undone","rejected"]', 'Saved outcomes: ' + JSON.stringify(outcomes));
    check(!JSON.stringify(saved).includes('changed by the page test'), 'The saved chat holds the diff');
    document.getElementById('navChats').click();
    let row = null;
    await waitFor(() => (row = [...document.querySelectorAll('#chatList .chat-row')]
      .find(item => item.textContent.includes('Please propose an edit to line 10.'))), 'The chat is not listed');
    row.querySelector('.chat-open').click();
    await waitFor(() => document.querySelector('#codeThread .code-reopen'), 'The chat did not reopen');
    const reopened = [...document.querySelectorAll('#codeThread .proposal')];
    check(reopened.length === 2 && reopened[0].textContent.includes('Undone') && reopened[1].textContent.includes('Rejected'),
          'The reopened chat does not show the outcomes');
    check(!reopened.some(item => item.querySelector('button')), 'A reopened proposal offers buttons');
    check(!reopened.some(item => item.textContent.includes('abcdefghijklmnopqrst')), 'A reopened proposal shows file text');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
