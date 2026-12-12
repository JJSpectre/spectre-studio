// Inject as /test.js on a desktop-enabled scratch server with a fake model and its own empty saved_chats.
// The Code page's welcome (C7g): shown while the thread is empty, with folder and attach actions,
// starters that only fill the question, and recent Code chats; plus the one-row top bar.
// The faked folder dialog picks a made-up folder named "workspace".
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

  const asks = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const request = new Request(input, init);
    if (new URL(request.url).pathname === '/api/code-ask') asks.push(await request.clone().json());
    return originalFetch.call(window, input, init);
  };

  try {
    document.getElementById('navCode').click();
    const page = document.getElementById('codePage');
    const welcome = page.querySelector('#codeWelcome');
    const question = document.getElementById('codeQuestion');
    const send = page.querySelector('#codeForm button[type="submit"]');
    const thread = document.getElementById('codeThread');
    check(welcome, 'The Code page has no welcome');
    await waitFor(() => document.getElementById('codeModel').value, 'The Code model never appeared');
    await waitFor(() => !document.getElementById('codeWorkspacePick').disabled, 'The page did not finish starting');

    // 1. Shown on an empty page, with its heading.
    check(shown(welcome) && welcome.textContent.includes('What are you working on?'), 'The welcome is not shown');

    // 2. Top bar: Model, Folder, Permission, Use my notes, in that order, on one row when wide.
    const controls = ['codeModel', 'codeWorkspacePick', 'codePermission', 'codeUseNotes'].map(id => document.getElementById(id));
    for (let index = 1; index < controls.length; index++) {
      check(controls[index - 1].compareDocumentPosition(controls[index]) & Node.DOCUMENT_POSITION_FOLLOWING,
            'Top bar out of order at ' + controls[index].id);
    }
    check([...page.querySelectorAll('.code-model-row label')].some(label => label.textContent.trim() === 'Folder'),
          'The folder button has no "Folder" label');
    check(!document.getElementById('codeWorkspaceName'), 'The separate folder name is still there');
    if (innerWidth >= 1200) {
      const tops = controls.map(node => (node.closest('label') || node).getBoundingClientRect());
      const middles = tops.map(box => box.top + box.height / 2);
      check(Math.max(...middles) - Math.min(...middles) < 24, 'The top bar is not one row: ' + middles.map(Math.round).join(', '));
    }

    // 3. A starter only fills the question.
    const starter = [...welcome.querySelectorAll('.starter')].find(button => button.textContent.includes('Explain an error'));
    check(welcome.querySelectorAll('.starter').length === 4 && starter, 'Expected four starters including "Explain an error"');
    starter.click();
    check(question.value.startsWith('Explain this error') && document.activeElement === question,
          'The starter did not fill and focus the question: ' + JSON.stringify(question.value));
    check(asks.length === 0, 'A starter sent a question');

    // 4. Attach opens the page's file chooser.
    const upload = document.getElementById('codeUpload');
    let opened = 0;
    upload.click = () => { opened++; };   // stands in for the native dialog
    [...welcome.querySelectorAll('button')].find(button => button.textContent.includes('Attach a code file')).click();
    check(opened === 1, 'Attach did not open the file chooser');
    delete upload.click;

    // 5. Choose folder through the welcome; the welcome stays until the first answer.
    const choose = [...welcome.querySelectorAll('button')].find(button => button.textContent.includes('Choose folder'));
    check(choose, 'The welcome has no Choose folder');
    choose.click();
    await waitFor(() => !document.getElementById('codeTree').hidden, 'The folder was not chosen');
    check(document.getElementById('codeWorkspacePick').textContent.includes('workspace'), 'The folder button does not show the folder');
    check(shown(welcome) && choose.textContent.includes('Change folder'), 'The welcome did not update after choosing a folder');

    // 6. Hidden once there's an answer.
    question.value = 'What is a list comprehension?';
    question.dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => !send.disabled, 'Send stayed disabled');
    send.click();
    await waitFor(() => asks.length === 1 && !question.disabled, 'Send did not complete');
    check(!shown(welcome), 'The welcome stayed after an answer');

    // 7. New chat brings it back, with the saved chat under Recent; opening it reopens the chat.
    [...page.querySelectorAll('#codeForm button')].find(button => button.textContent.trim() === 'New chat').click();
    check(shown(welcome), 'New chat did not bring the welcome back');
    let recent = null;
    await waitFor(() => (recent = [...welcome.querySelectorAll('.recent-code button')]
      .find(button => button.textContent.includes('What is a list comprehension?'))), 'The chat is not under Recent Code chats');
    check(recent.textContent.includes('workspace'), 'The recent chat does not name its folder');
    recent.click();
    await waitFor(() => thread.querySelector('.code-reopen') && thread.querySelectorAll('.turn').length === 1,
                  'The recent chat did not reopen');
    check(!shown(welcome), 'The welcome covers the reopened chat');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
