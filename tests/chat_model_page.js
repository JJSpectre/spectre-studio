// Inject as /test.js on a scratch server started with FAKE_MODELS=engine: made-up models Big 27B (vision,
// tools, loaded), Coder 14B (tools, not loaded) and Tiny 1.5B (loaded, Keep loaded), with Chat and Image
// questions saved as Big, and one made-up course so Chat's Send works (nothing is searched). The fake
// backend records loads and ejects; /test-calls reports them. E5: Chat's Model field (session only, Make
// default), the sidebar's per-feature card, the Load dialog's checkboxes, and the "isn't loaded" card.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  async function waitFor(predicate, message, seconds = 10) {
    const deadline = performance.now() + seconds * 1000;
    while (!predicate()) {
      check(performance.now() < deadline, message);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const sent = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    // The page's api() always sends a JSON string body, so it's read from init (no Request clone).
    const path = new URL(String(input), location.href).pathname;
    if (/^\/api\/(engine-role|model|model-load|ask)$/.test(path)) sent.push([path, JSON.parse(init?.body || '{}')]);
    return originalFetch.call(window, input, init);
  };
  const post = async (path, body = {}) => (await originalFetch(path, {method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Study-Token': token}, body: JSON.stringify(body)})).json();
  const changes = async () => JSON.stringify((await post('/test-calls')).changes);
  const picker = () => document.getElementById('model');
  const menu = () => document.getElementById('modelMenu');
  const rows = () => [...menu().querySelectorAll('[role="option"]')];
  const row = id => rows().find(option => option.value === id);
  async function openPicker() {
    if (!menu().matches(':popover-open')) picker().click();
    await waitFor(() => rows().length > 0 && menu().matches(':popover-open'), 'The model list did not open');
  }
  const roleLine = name => [...document.querySelectorAll('#modelCard .role-line')].find(line => line.querySelector('span').textContent === name);

  try {
    // 1. The Model field is in Chat's top bar; the sidebar shows a per-feature card instead of a picker.
    document.getElementById('navChat').click();
    await waitFor(() => picker().value === 'maker/big-27b' && !picker().disabled, 'The Model field never filled');
    check(picker().closest('.bar') && document.querySelector('label[for="model"]').textContent === 'Model', 'Model is not in Chat’s top bar');
    check(!document.querySelector('.side select'), 'The sidebar still has a picker');
    await waitFor(() => roleLine('Chat') && roleLine('Chat').textContent.includes('Big 27B'), 'The sidebar card has no Chat line');
    check(roleLine('Chat').querySelector('.dot.on') && roleLine('Code').textContent.includes('Big 27B'), 'Card: ' + document.getElementById('modelCard').textContent);

    // 2. Labels come from what the backend reports.
    await openPicker();
    const codes = id => [...row(id).querySelectorAll('abbr')].map(code => code.textContent).join(' ');
    check(codes('maker/big-27b') === 'VIS TOOL' && codes('maker/coder-14b') === 'TOOL' &&
          codes('maker/tiny-1.5b') === '', 'Model codes: ' + menu().textContent);
    check(document.getElementById('makeDefault').hidden, 'Make default shows for the default');
    const scope = () => document.getElementById('chatModelScope').textContent;
    check(scope() === 'Fake Runtime · Chat default', 'Under the picker: ' + scope());
    check(document.getElementById('stripModelSub').textContent === 'Fake Runtime · loaded' &&
          document.getElementById('stripModelSub').title.includes('vision, tools'), 'The status strip is wrong');

    // 3. Picking a model that isn't loaded asks first, with checkboxes: checked except Keep loaded.
    row('maker/coder-14b').click();
    const load = document.getElementById('loadDialog');
    await waitFor(() => load.open, 'Picking an unloaded model did not ask first');
    const boxes = [...load.querySelectorAll('#loadList input[type=checkbox]')];
    const box = name => boxes.find(item => item.closest('li').textContent.includes(name));
    check(boxes.length === 2 && box('Big 27B').checked && !box('Tiny 1.5B').checked, 'Checkboxes: ' + load.textContent);
    check(document.activeElement === load.querySelector('.cancel'), 'Cancel is not focused');
    check(await changes() === '[]', 'Asking loaded or ejected something');
    box('Big 27B').click();   // keep Big loaded too
    load.querySelector('[type=submit]').click();
    await waitFor(() => roleLine('Chat').textContent.includes('Coder 14B'), 'The card did not follow the session pick');
    check(await changes() === '[["load","maker/coder-14b"]]', 'Only checked models may be unloaded: ' + await changes());
    check(JSON.stringify(sent.find(item => item[0] === '/api/model')[1].unload) === '[]', 'Unload sent: ' + JSON.stringify(sent));
    check(roleLine('Chat').textContent.includes('This session'), 'The card does not say "This session"');
    check(scope() === 'Fake Runtime · this session, Chat and Projects', 'Under the picker: ' + scope());

    // 4. Make default saves the session pick as Chat's default.
    const make = document.getElementById('makeDefault');
    await waitFor(() => !make.hidden, 'Make default did not appear');
    make.click();
    await waitFor(() => make.hidden, 'Make default did not hide after saving');
    check(JSON.stringify(sent.find(item => item[0] === '/api/engine-role')[1]) === '{"role":"chat","model":"maker/coder-14b"}', 'Saved: ' + JSON.stringify(sent));
    const help = document.getElementById('modelHelp');
    help.focus();
    const details = document.getElementById(help.getAttribute('aria-controls'));
    await waitFor(() => details.matches(':popover-open') && details.textContent.includes('Default for Chat'),
      'The model help did not reflect the saved default');
    details.hidePopover();
    check(!roleLine('Chat').textContent.includes('This session'), 'The card still says "This session"');

    // 5. The Chat model gets unloaded elsewhere: the question is kept and Load… is offered.
    await post('/api/model-eject', {model: 'maker/coder-14b'});
    document.getElementById('navChat').click();
    await waitFor(() => !document.getElementById('send').disabled || document.getElementById('question').value === '', 'Chat did not start');
    const question = document.getElementById('question');
    question.value = 'What is a hash table?';
    question.dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => !document.getElementById('send').disabled, 'Send stayed disabled');
    document.getElementById('send').click();
    const offer = () => [...document.querySelectorAll('#thread button')].find(button => button.textContent === 'Load…');
    await waitFor(offer, 'No Load… offer after "isn’t loaded"');
    check(document.getElementById('thread').textContent.includes('Coder 14B isn’t loaded') ||
          document.getElementById('thread').textContent.includes("Coder 14B isn't loaded"), 'The stop does not name the model');
    check(question.value === 'What is a hash table?', 'The question was not kept');
    offer().click();
    await waitFor(() => load.open, 'Load… did not ask first');
    load.querySelector('[type=submit]').click();
    await waitFor(() => sent.filter(item => item[0] === '/api/ask').length === 2, 'The kept question was not sent after loading');
    check((await changes()).endsWith('["load","maker/coder-14b"]]'), 'Backend calls: ' + await changes());

    // 6. Change in Engine opens the Engine page.
    document.querySelector('#modelCard .link-button').click();
    check(document.getElementById('shell').dataset.page === 'enginePage', 'Change in Engine did not open Engine');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
