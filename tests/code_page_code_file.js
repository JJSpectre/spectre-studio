// Inject as /test.js on a desktop-enabled scratch server with a fake model (loaded context 8,192).
// Attaches a source file to a Code question with no folder chosen. Headless Edge can't drive the
// native file dialog, so the paperclip is checked to open the page's file chooser, and the files are
// then put on that real <input type="file"> with its change event, as the browser does after a pick.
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
    const chips = document.getElementById('codeAttachments');
    const warn = form.querySelector('.fit-warn');
    await waitFor(() => document.getElementById('codeModel').value, 'The Code model never appeared');

    const clip = form.querySelector('button[aria-label="Attach a code file"]');
    const chooser = page.querySelector('input[type="file"]');
    check(clip && chooser, 'The Code composer needs an "Attach a code file" button and file chooser');
    await waitFor(() => !clip.disabled, 'The paperclip stayed disabled');   // disabled while the page starts up
    let opened = 0;
    chooser.click = () => { opened++; };   // stands in for the native dialog
    clip.click();
    check(opened === 1, 'The paperclip did not open the file chooser');
    delete chooser.click;

    async function pick(name, text) {
      const files = new DataTransfer();
      files.items.add(new File([text], name, {type: 'text/plain'}));
      chooser.files = files.files;
      chooser.dispatchEvent(new Event('change', {bubbles: true}));
    }

    // 1. An unsupported type is refused with Chat's message, and nothing is attached.
    await pick('notes.exe', 'MZ');
    const visibleText = () => [...page.querySelectorAll('[role="status"]')].filter(shown).map(n => n.textContent).join(' ');
    await waitFor(() => visibleText().includes('Choose a supported source file, such as .py, .js, or .java.'),
                  'No message for an unsupported file');
    check(!shown(chips), 'An unsupported file was attached');

    // 2. A small file: chip, Send, code_file sent, no folder, name in the bubble, chip cleared.
    const text = 'def average(scores):\n    return sum(scores) / len(scores)\n';
    await pick('grades.py', text);
    await waitFor(() => shown(chips), 'No chip for grades.py');
    check(chips.textContent.includes('grades.py') && chips.textContent.includes('2 lines') &&
          chips.textContent.includes('tokens'), 'Unexpected chip: ' + chips.textContent);
    check(!visibleText().includes('Choose a supported source file'), 'The old error stayed');
    question.value = 'Why does this crash on an empty list?';
    question.dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => !send.disabled, 'Send stayed disabled');
    send.click();
    await waitFor(() => turns.length === 1 && !question.disabled, 'Send did not complete');
    const {body, status} = turns[0];
    check(status === 200, 'The request failed: ' + JSON.stringify(turns[0].reply));
    check(body.code_file && body.code_file.name === 'grades.py' && body.code_file.text === text,
          'Sent the wrong file: ' + JSON.stringify(body.code_file));
    check(!('ask_file' in body) && body.workspace_id == null, 'Sent a workspace file or folder');
    const bubble = [...page.querySelectorAll('#codeThread .turn .bubble')].at(-1);
    check(bubble.textContent.includes('grades.py'), 'The question does not show the file name');
    check(!shown(chips), 'The chip stayed after Send');

    // 3. A 32 KiB file is too large for the 8,192 context: warning, no "Use lines", Send off; ✕ fixes it.
    await pick('big.py', ('x = 1\n'.repeat(6000)).slice(0, 32 * 1024));
    await waitFor(() => shown(chips), 'No chip for big.py');
    question.value = 'And this one?';
    question.dispatchEvent(new Event('input', {bubbles: true}));
    check(shown(warn) && warn.textContent.includes('big.py is too large for this question.'),
          'No fit warning for the large file');
    check(!warn.querySelector('button'), 'A standalone file has no shown lines to offer');
    check(send.disabled, 'Send stayed enabled for a file that does not fit');
    chips.querySelector('.remove').click();
    check(!shown(warn) && !send.disabled, 'Removing the file did not bring Send back');
    check(turns.length === 1, 'Something was sent before Send');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
