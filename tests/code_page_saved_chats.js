// Inject as /test.js on a desktop-enabled scratch server with a fake model. The scratch server has its
// own empty saved_chats folder. The faked folder dialog picks a made-up folder named "workspace" holding
// big.py; asked to "read big.py", the fake model reads lines 10–12 and 30–31 and cites them.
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
  const shown = node => Boolean(node && node.getClientRects().length);

  const turns = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const request = new Request(input, init);
    if (new URL(request.url).pathname !== '/api/code-ask') return originalFetch.call(window, input, init);
    const body = await request.clone().json();
    const response = await originalFetch.call(window, request);
    turns.push({body, status: response.status, reply: await response.clone().json()});
    return response;
  };

  try {
    document.getElementById('navCode').click();
    const page = document.getElementById('codePage');
    const form = page.querySelector('form.composer');
    const question = form.querySelector('textarea');
    const send = form.querySelector('button[type="submit"]');
    const thread = document.getElementById('codeThread');
    const pick = document.getElementById('codeWorkspacePick');
    await waitFor(() => document.getElementById('codeModel').value, 'The Code model never appeared');

    async function chooseFolder() {
      await waitFor(() => !pick.disabled, 'Choose folder stayed disabled');
      pick.click();
      await waitFor(() => !document.getElementById('codeTree').hidden, 'The folder was not chosen');
    }
    async function ask(text) {
      const before = turns.length;
      question.value = text;
      question.dispatchEvent(new Event('input', {bubbles: true}));
      await waitFor(() => !send.disabled, 'Send stayed disabled');
      send.click();
      await waitFor(() => turns.length > before && !question.disabled, 'Send did not complete');
      const turn = turns.at(-1);
      check(turn.status === 200, 'The request failed: ' + JSON.stringify(turn.reply));
      check(turn.reply.chat && turn.reply.chat.id, 'The answer was not saved: ' + JSON.stringify(turn.reply.chat));
      return turn;
    }

    // 1. Two answers make one saved chat.
    await chooseFolder();
    const first = await ask('Please read big.py and explain it.');
    check(first.body.chat == null, 'The first question sent a chat id');
    const id = first.reply.chat.id;
    const second = await ask('Thanks, that helps.');
    check(second.body.chat === id && second.reply.chat.id === id && second.reply.chat.questions === 2,
          'The second answer did not join the same chat');

    // 2. The shared History and saved conversations both list the same Code chat.
    const history=document.getElementById('chatHistory');
    if (!shown(history)) document.getElementById('codeHistoryOpen').click();
    await waitFor(() => shown(history) && [...history.querySelectorAll('.history-row')]
      .some(item => item.title === first.reply.chat.title && item.textContent.includes('Code')),
      'The Code chat is missing from shared History');
    document.getElementById('navChats').click();
    const row = await (async () => {
      let found = null;
      await waitFor(() => (found = [...document.querySelectorAll('#chatList .chat-row')]
        .find(item => item.textContent.includes('Please read big.py and explain it.'))), 'The chat is not listed');
      return found;
    })();
    check(row.querySelector('.mode-chip')?.textContent === 'Code', 'The chat is not labeled Code');

    // 3. Opening it returns to the Code page with its answers, references and the folder banner.
    row.querySelector('.chat-open').click();
    const onPage = () => document.getElementById('shell').dataset.page;   // other pages are visibility: hidden
    check(onPage() === 'chatsPage', 'Saved chats did not open');
    await waitFor(() => onPage() === 'codePage' && thread.querySelector('.code-reopen'), 'The chat did not reopen on Code');
    check(thread.querySelectorAll('.turn').length === 2, 'The reopened chat does not have its 2 answers');
    check(document.getElementById('codeTree').hidden, 'Reopening kept the folder');
    check(thread.textContent.includes('This chat used the folder “workspace”. Choose it again to let the assistant read files.'),
          'Missing the folder banner: ' + thread.textContent.slice(0, 200));
    check(thread.textContent.includes('Earlier answers are shown here but aren’t sent to the model.'),
          'Missing the note about earlier answers');
    const firstTurn = thread.querySelectorAll('.turn')[0];
    const cards = [...firstTurn.querySelectorAll('.agent-reference')].filter(shown);
    check(cards.length === 2 && cards[0].textContent.includes('Lines 10–12'), 'The references were not redrawn');
    check(!firstTurn.querySelector('.agent-reference button'), 'A reopened answer offers Open in preview without a folder');
    check(firstTurn.querySelectorAll('.answer .citation').length === 2, 'The [n] links were not redrawn');
    check(firstTurn.querySelector('.agent-activity summary').textContent === 'File activity (2)', 'Activity not redrawn');

    // 4. Choosing the folder again keeps the reopened answers, and the next answer joins the same chat.
    await chooseFolder();
    check(thread.querySelectorAll('.turn').length === 2, 'Choosing the folder cleared the reopened chat');
    const third = await ask('One more question.');
    check(third.body.chat === id && third.body.conversation_id == null, 'The reopened chat did not continue');
    check(third.reply.chat.questions === 3, 'The third answer was not saved to the same chat');

    // 5. New chat starts over.
    const newChat = [...form.querySelectorAll('button')].find(button => button.textContent.trim() === 'New chat');
    check(newChat, 'The Code composer has no New chat button');
    newChat.click();
    check(thread.querySelectorAll('.turn').length === 0, 'New chat kept the old answers');
    const fourth = await ask('A fresh question.');
    check(fourth.body.chat == null && fourth.reply.chat.id !== id, 'New chat did not start a new saved chat');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
