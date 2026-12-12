// Inject as /test.js on a desktop-enabled scratch server with a fake model.
// The fake Code model reports a loaded context of 8,192 tokens, and the faked folder dialog picks a
// made-up folder holding big.py: 1,200 lines of 33 characters (about 13,600 tokens in all, about
// 4,500 for the 400 lines the preview shows). Nothing here loads a model or reads real files.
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
  let modelReads = 0, unknownContext = false;
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const request = new Request(input, init);
    const path = new URL(request.url).pathname;
    if (path === '/api/code-ask') {
      const body = await request.clone().json();
      const response = await originalFetch.call(window, request);
      turns.push({body, status: response.status, reply: await response.clone().json()});
      return response;
    }
    if (path === '/api/code-model' && unknownContext) {
      // Stands in for a backend that doesn't report the loaded context length.
      const out = await (await originalFetch.call(window, request)).json();
      modelReads++;
      return new Response(JSON.stringify({...out, context: null}),
                          {status: 200, headers: {'Content-Type': 'application/json'}});
    }
    return originalFetch.call(window, input, init);
  };

  try {
    document.getElementById('navCode').click();
    const page = document.getElementById('codePage');
    const question = page.querySelector('textarea');
    const send = question.form.querySelector('button[type="submit"]');
    const warn = page.querySelector('.fit-warn');
    const chips = document.getElementById('codeAttachments');
    check(warn && warn.getAttribute('role') === 'alert', 'The fit warning needs role="alert"');
    await waitFor(() => document.getElementById('codeModel').value, 'The Code model never appeared');

    function type(text) {
      question.value = text;
      question.dispatchEvent(new Event('input', {bubbles: true}));
    }
    async function openTree() {
      const tree = document.getElementById('codeTree');
      if (!tree.open) tree.querySelector('summary').click();
      await waitFor(() => tree.open, 'The file tree did not open');
    }
    async function attachWholeFile() {
      await openTree();
      const findFile = () => [...page.querySelectorAll('.code-tree-file')].find(b => b.textContent === 'big.py');
      await waitFor(findFile, 'big.py is missing from the tree');   // the tree loads after the folder is chosen
      const file = findFile();
      file.click();
      await waitFor(() => document.getElementById('codePreviewStatus').textContent === 'Lines 1–400 of 1200',
                    'The preview did not show lines 1–400');
      const ask = [...page.querySelectorAll('#codePreviewControls button')]
        .find(b => b.textContent === 'Ask about this file');
      ask.click();
      await waitFor(() => shown(chips.querySelector('.chip')), 'No chip after Ask about this file');
    }
    async function sendAndWait() {
      const before = turns.length;
      send.click();
      await waitFor(() => turns.length > before, 'Send did not make a Code request');
      const turn = turns.at(-1);
      check(turn.status === 200 && turn.reply.answer, 'The Code request failed: ' + JSON.stringify(turn.reply));
      await waitFor(() => !question.disabled, 'The page stayed busy after the answer');
      return turn.body;
    }

    // 1. Choose the made-up folder with the real button (the dialog is faked by the server).
    const pick = document.getElementById('codeWorkspacePick');
    await waitFor(() => !pick.disabled, 'Choose folder stayed disabled');
    pick.click();
    await waitFor(() => !document.getElementById('codeTree').hidden,
                  'The folder was not chosen: ' + document.getElementById('codeWorkspaceMessage').textContent);

    // 2. The whole file is too large: warning, Send off, Enter does nothing, nothing sent.
    await attachWholeFile();
    type('What does this file do?');
    check(chips.textContent.includes('Lines 1–1200'), 'The chip should show the whole file');
    check(chips.querySelector('.chip').classList.contains('too-big'), 'The chip is not marked too large');
    check(shown(warn), 'The fit warning is not shown');
    check(warn.textContent.includes('big.py is too large for this question.') &&
          warn.textContent.includes('Nothing has been sent.') && warn.textContent.includes('8,192'),
          'Unexpected warning: ' + warn.textContent);
    check(send.disabled, 'Send stayed enabled for a file that does not fit');
    question.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await new Promise(resolve => setTimeout(resolve, 200));
    check(turns.length === 0, 'Something reached the model before Send');
    check(document.documentElement.scrollWidth <= document.documentElement.clientWidth,
          'The page scrolls sideways with the warning shown');

    // 3. "Use lines 1–400 instead" swaps the chip, clears the warning and is what gets sent.
    const useShown = [...warn.querySelectorAll('button')].find(b => b.textContent.startsWith('Use lines 1–400 instead'));
    check(useShown, 'Missing "Use lines 1–400 instead": ' + warn.textContent);
    useShown.click();
    check(chips.textContent.includes('Lines 1–400') && !shown(warn) && !send.disabled,
          'Using the shown lines did not fix the fit');

    // 4. A long question can push the same lines over; shortening it brings Send back.
    type('x'.repeat(3900));
    check(shown(warn) && send.disabled, 'A long question did not make the lines too large');
    check(![...warn.querySelectorAll('button')].length, 'Offered the range that is already attached');
    type('What does this file do?');
    check(!shown(warn) && !send.disabled, 'Shortening the question did not clear the warning');
    check(turns.length === 0, 'Something reached the model before Send');
    let body = await sendAndWait();
    check(body.ask_file && body.ask_file.start === 1 && body.ask_file.end === 400, 'Sent the wrong lines');
    check(!shown(chips), 'The chip stayed after Send');

    // 5. Removing a too-large chip brings Send back, and nothing is attached.
    await attachWholeFile();
    type('And without the file?');
    check(send.disabled, 'Send stayed enabled for a file that does not fit');
    chips.querySelector('.remove').click();
    check(!shown(warn) && !send.disabled, 'Removing the chip did not clear the warning');
    body = await sendAndWait();
    check(!('ask_file' in body), 'A removed attachment was sent');

    // 6. An unknown context warns on the chip, keeps Send, and the server decides.
    unknownContext = true;
    document.getElementById('navChat').click();
    document.getElementById('navCode').click();
    await waitFor(() => modelReads > 0, 'The Code model was not read again');
    await new Promise(resolve => setTimeout(resolve, 100));
    await attachWholeFile();
    type('What does this file do?');
    check(chips.textContent.includes('Context size unknown. This may be too large.'),
          'The chip does not say the context size is unknown');
    check(!shown(warn) && !send.disabled, 'An unknown context blocked Send');
    body = await sendAndWait();
    check(body.ask_file && body.ask_file.end === 1200, 'The whole file was not sent');
    check(turns.length === 3, 'Expected exactly one Code request per Send');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
