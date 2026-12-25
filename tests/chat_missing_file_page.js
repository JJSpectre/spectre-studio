// A chat limited to one file whose file is gone: Chat says so and pauses searching, while Ask anything still
// answers without any excerpt. Run at 1360x860 and 690x510 with docs/private/tools/run_shared_history_page.py
// (synthetic histories and fake model; /test-remove-note deletes the scratch note).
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
  const shown = node => Boolean(node && node.checkVisibility({visibilityProperty: true}));
  const turns = () => [...byId('thread').querySelectorAll('.turn')];
  function pick(id, value) {
    byId(id).value = value;
    byId(id).dispatchEvent(new Event('change', {bubbles: true}));
  }
  function type(text) {
    byId('question').value = text;
    byId('question').dispatchEvent(new Event('input', {bubbles: true}));
  }
  const post = async path => (await fetch(path, {method: 'POST', body: '{}', headers: {'Content-Type': 'application/json',
    'X-Study-Token': document.querySelector('meta[name=study-token]').content}})).json();

  try {
    await statusReady;
    const before = await post('/test-retrieval');
    await post('/test-remove-note');

    stage = 'REOPEN';
    byId('navChats').click();
    const row = () => [...document.querySelectorAll('#chatList .chat-open')].find(open => open.textContent.includes('Synthetic grounded chat'));
    await waitFor(row, 'The chat is not listed');
    row().click();
    await waitFor(() => turns().length === 1 && shown(byId('filesBanner')), 'No warning about the missing file');
    check(/approved\.md.*no longer in notes/.test(byId('filesBanner').textContent), 'The warning names the wrong file: ' + byId('filesBanner').textContent);
    check(byId('thread').textContent.includes('Cells use energy'), 'The saved answer is gone');

    stage = 'PAUSED';
    type('What does the handout say about energy?');
    check(byId('send').disabled, 'Send is on while the chosen file is missing');
    byId('question').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await new Promise(resolve => setTimeout(resolve, 400));
    let now = await post('/test-retrieval');
    check(turns().length === 1 && now.searches === before.searches && now.answers === before.answers, 'It searched or answered');

    stage = 'ASK ANYTHING';
    pick('mode', 'general');
    check(!byId('send').disabled, 'Ask anything is paused too');
    byId('send').click();
    await waitFor(() => turns().length === 2 && turns()[1].querySelector('.rate') && !byId('question').disabled, 'Ask anything did not answer');
    now = await post('/test-retrieval');
    check(now.searches === before.searches && now.answers === before.answers + 1, 'Ask anything searched the notes');
    check(!now.sent.includes('NOTE-FIXTURE') && !now.sent.includes('Cells use energy'), 'Library text was sent');

    stage = 'STILL PAUSED';
    pick('mode', 'explain');
    type('And the handout?');
    check(shown(byId('filesBanner')) && byId('send').disabled, 'Going back to the library lost the pause');
    [...byId('filesBanner').querySelectorAll('button')].find(button => button.textContent === 'Search all files in Biology').click();
    check(!shown(byId('filesBanner')) && !byId('send').disabled, 'Choosing what to search did not end the pause');
    check(now.model_changes.length === 0, 'A model was loaded or ejected');
    output.textContent = 'PASS';
  } catch (error) {
    output.textContent = 'FAIL [' + stage + '] ' + error.message;
  }
})();
