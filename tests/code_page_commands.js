// Inject as /test.js on a desktop-enabled scratch server with a fake model, its own saved_chats, and a
// made-up folder. Asked to "propose a command", the fake model proposes a harmless python -c print and a
// refused `cmd /c dir`; asked for "a slow command", a 60-second sleep. Ask before running (C9): the cards,
// Run once, the output going with the next question, Stop, Don't run, and the reopened saved chat.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  async function waitFor(predicate, message, seconds = 15) {
    const deadline = performance.now() + seconds * 1000;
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
  const buttons = card => [...card.querySelectorAll('button')].map(item => item.textContent.trim());
  const press = (card, name) => [...card.querySelectorAll('button')].find(item => item.textContent.trim() === name).click();

  try {
    document.getElementById('navCode').click();
    const page = document.getElementById('codePage');
    const question = document.getElementById('codeQuestion');
    const send = page.querySelector('#codeForm button[type="submit"]');
    const permission = document.getElementById('codePermission');
    const pick = document.getElementById('codeWorkspacePick');
    await waitFor(() => document.getElementById('codeModel').value && !pick.disabled, 'The page did not start');

    // 1. Ask before running needs a folder, then describes itself.
    check(permission.options[2].disabled, 'Ask before running was available without a folder');
    pick.click();
    await waitFor(() => !document.getElementById('codeTree').hidden, 'The folder was not chosen');
    check(!permission.options[2].disabled && permission.options[2].textContent === 'Ask before running',
          'Ask before running did not become available: ' + permission.options[2].textContent);
    permission.value = 'run';
    permission.dispatchEvent(new Event('change', {bubbles: true}));
    check(document.getElementById('codePermissionNote').textContent.includes('Ask before running'),
          'The Activity column does not describe Ask before running');

    async function ask(text) {
      const before = asks.length;
      question.value = text;
      question.dispatchEvent(new Event('input', {bubbles: true}));
      await waitFor(() => !send.disabled, 'Send stayed disabled');
      send.click();
      await waitFor(() => asks.length > before && !question.disabled, 'Send did not complete');
      return [...document.querySelectorAll('#codeThread .turn')].at(-1);
    }

    // 2. A proposed command and a refused one.
    let turn = await ask('Please propose a command.');
    check(asks.at(-1).permission === 'run', 'The question did not ask for commands');
    const [card, refused] = turn.querySelectorAll('.command');
    check(card && refused, 'Expected two command cards');
    check(card.querySelector('.cmd').textContent === `python -c "print('hello from the page test')"`, 'The command is not shown exactly');
    check(/python\.exe/i.test(card.textContent), 'The program path is not shown');
    // The page's wording uses typographic apostrophes (’).
    check(JSON.stringify(buttons(card)) === '["Don’t run","Run once"]', 'Buttons: ' + JSON.stringify(buttons(card)));
    check(refused.textContent.includes('Can’t run this') && refused.textContent.includes('shell') && !buttons(refused).length,
          'The refused card is wrong: ' + refused.textContent);
    check([...document.querySelectorAll('#codeActivityBody li')].some(item => item.textContent.includes('Proposed a command')),
          'Activity does not list the proposal');

    // 3. Run once shows the output; the next question sends it.
    press(card, 'Run once');
    await waitFor(() => card.textContent.includes('Exit code 0'), 'The command did not finish: ' + card.textContent.slice(-200));
    check(card.querySelector('.run-out').textContent.includes('hello from the page test'), 'The output is missing');
    check(!buttons(card).length, 'Buttons stayed after running');
    turn = await ask('What did it print?');
    check(turn.textContent.includes('The output said hello.'), 'The output did not go with the next question');

    // 4. A slow command: the page waits, and Stop ends it.
    turn = await ask('Please propose a slow command.');
    const slow = turn.querySelector('.command');
    press(slow, 'Run once');
    await waitFor(() => buttons(slow).includes('Stop'), 'Stop did not appear');
    check(send.disabled && question.disabled, 'The page took questions while a command ran');
    press(slow, 'Stop');
    await waitFor(() => slow.textContent.includes('Stopped'), 'Stop did not finish: ' + slow.textContent.slice(-200));
    await waitFor(() => !question.disabled, 'The page stayed busy after Stop');

    // 5. Don't run.
    turn = await ask('Please propose a command again.');
    const declined = turn.querySelector('.command');
    press(declined, 'Don’t run');
    await waitFor(() => declined.textContent.includes('Not run'), "Don't run did not finish");

    // 6. The saved chat keeps outcomes without output; reopened cards have no buttons.
    const saved = await call('chat', {id: asks.at(-1).chat});
    const outcomes = saved.turns.flatMap(item => item.commands || []).map(item => item.state);
    // The second "propose a command" also brings the refused cmd example again.
    check(JSON.stringify(outcomes) === '["finished","refused","stopped","declined","refused"]', 'Saved outcomes: ' + JSON.stringify(outcomes));
    check(!JSON.stringify(saved).includes('hello from the page test\\n'), 'The saved chat holds output');
    document.getElementById('navChats').click();
    let row = null;
    await waitFor(() => (row = [...document.querySelectorAll('#chatList .chat-row')]
      .find(item => item.textContent.includes('Please propose a command.'))), 'The chat is not listed');
    row.querySelector('.chat-open').click();
    await waitFor(() => document.querySelector('#codeThread .code-reopen'), 'The chat did not reopen');
    const reopened = [...document.querySelectorAll('#codeThread .command')];
    check(reopened.length === 5, 'Reopened cards: ' + reopened.length);
    check(reopened[0].textContent.includes('Exit code 0') && reopened[0].textContent.includes('output isn’t saved'),
          'The reopened run is wrong: ' + reopened[0].textContent);
    check(!reopened.some(item => item.querySelector('button, .run-out')), 'A reopened card offers buttons or output');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
