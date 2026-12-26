// Inject as /test.js on a scratch server started with FAKE_MODELS=engine: made-up models Big 27B (vision,
// tools, loaded), Coder 14B (tools, not loaded) and Tiny 1.5B (loaded, Keep loaded), with Chat and Image
// questions saved as Big. The fake backend records loads and ejects; /test-calls reports them and
// /test-offline makes it stop answering. The Engine page (E4): defaults, the models table, Keep loaded,
// ask-first Load and Eject, the sidebar's session pick, and the offline banner.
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
    const request = new Request(input, init);
    const path = new URL(request.url).pathname;
    if (/^\/api\/(engine-role|engine-keep|model-load|model-eject)$/.test(path)) sent.push([path, await request.clone().json()]);
    return originalFetch.call(window, input, init);
  };
  const post = async (path, body = {}) => (await originalFetch(path, {method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Study-Token': token}, body: JSON.stringify(body)})).json();
  const changes = async () => JSON.stringify((await post('/test-calls')).changes);
  // One card per installed model since redesign D4 (it was a table row).
  const row = name => [...document.querySelectorAll('#engineModels .model-panel')].find(item => item.textContent.includes(name));
  const role = name => document.querySelector(`#engineRoles [data-role="${name}"]`);
  const picker = name => role(name).querySelector('.engine-role-model');
  function modelOptions(name) {
    const trigger = picker(name);
    trigger.click();
    return [...document.getElementById(trigger.getAttribute('popovertarget')).querySelectorAll('[role=option]')];
  }
  const press = (scope, label) => [...scope.querySelectorAll('button')].find(item => item.textContent.trim() === label).click();

  try {
    // 1. Engine is last in the sidebar, before Settings, and opens its page.
    const navs = [...document.querySelectorAll('nav .nav:not(#navSettings)')];
    check(navs.at(-1).id === 'navEngine' && navs.at(-1).textContent.includes('Engine'), 'Engine is not last in the sidebar');
    navs.at(-1).click();
    check(document.getElementById('shell').dataset.page === 'enginePage', 'The Engine page did not open');
    await waitFor(() => row('Tiny 1.5B'), 'The models table did not fill');

    // 2. Defaults: Chat and Image questions saved as Big; Code has none, so it uses Chat's model.
    check(picker('chat').value === 'maker/big-27b', 'Chat default is not Big 27B');
    check(picker('code').value === 'maker/big-27b', 'Code does not show Chat’s model');
    check(role('code').textContent.includes('No default · uses Chat’s model'), 'Code does not say why it uses Big: ' + role('code').textContent);
    const labels = modelOptions('chat').map(option => option.textContent);
    check(labels.some(text => text.startsWith('Big 27B') && text.includes('27B · Loaded')), 'Option labels lack the size: ' + labels.join(' | '));
    check(labels.some(text => text.includes('Tiny 1.5B') && text.includes('Loaded · Keep Loaded')),
          'The kept-loaded model is not marked: ' + labels.join(' | '));
    const image = modelOptions('image');
    check(image.find(option => option.textContent.startsWith('Coder 14B')).disabled, 'Image questions offer a model without vision');

    // 3. The model cards (a table before redesign D4).
    const big = row('Big 27B');
    check(big.textContent.includes('17.7 GB') && big.textContent.includes('27B') && big.textContent.includes('Q4_K_M') &&
          big.textContent.includes('32,768 / 262,144'), 'Big 27B card facts: ' + big.textContent);
    check(big.textContent.includes('Chat, Image questions, Code assistant'), 'Big 27B "used for" is wrong: ' + big.textContent);
    check(row('Tiny 1.5B').querySelector('input[type=checkbox]').checked, 'Tiny 1.5B is not marked Keep loaded');
    check(row('Coder 14B').textContent.includes('Not loaded'), 'Coder 14B is not shown as not loaded');

    // 4. A new Code default saves and loads nothing.
    modelOptions('code').find(option => option.value === 'maker/coder-14b').click();
    // The card's own state: the picker's rows inside the card also say "Not loaded".
    await waitFor(() => role('code').querySelector('.role-read').textContent.includes('Not loaded'), 'The Code row did not update');
    check(JSON.stringify(sent.at(-1)) === '["/api/engine-role",{"role":"code","model":"maker/coder-14b"}]', 'Sent: ' + JSON.stringify(sent.at(-1)));
    check(await changes() === '[]', 'Choosing a default loaded or ejected a model');
    check(role('code').textContent.includes('Saved'), 'No "Saved" confirmation');

    // 5. Keep loaded saves.
    row('Coder 14B').querySelector('input[type=checkbox]').click();
    await waitFor(() => sent.at(-1)[0] === '/api/engine-keep', 'Keep loaded was not saved');
    check(JSON.stringify(sent.at(-1)[1]) === '{"model":"maker/coder-14b","keep":true}', 'Keep sent: ' + JSON.stringify(sent.at(-1)[1]));
    // The click checks the box at once; wait for the saved state (the box is disabled while it saves).
    await waitFor(() => { const box = row('Coder 14B').querySelector('input[type=checkbox]'); return box.checked && !box.disabled; },
                  'Keep loaded did not stay checked');
    row('Coder 14B').querySelector('input[type=checkbox]').click();
    await waitFor(() => !row('Coder 14B').querySelector('input[type=checkbox]').checked, 'Keep loaded did not clear');

    // 6. Eject asks first; Cancel ejects nothing.
    const dialog = document.getElementById('ejectDialog');
    press(row('Big 27B'), 'Eject…');
    await waitFor(() => dialog.open, 'Eject did not ask first');
    check(document.activeElement === dialog.querySelector('.cancel'), 'Cancel is not focused');
    // Planner and Hard questions have no choice of their own, so they use Chat's model too (2026-12-14).
    check(dialog.textContent.includes('Eject Big 27B?') &&
          dialog.textContent.includes('Chat, Image questions, Planner and Hard questions use it.'),
          'The Eject dialog does not name the model and its features: ' + dialog.textContent);
    dialog.querySelector('.cancel').click();
    check(!dialog.open && await changes() === '[]', 'Cancel ejected something');
    press(row('Big 27B'), 'Eject…');
    await waitFor(() => dialog.open, 'Eject did not ask again');
    dialog.querySelector('[type=submit]').click();
    await waitFor(() => row('Big 27B').textContent.includes('Not loaded'), 'Big 27B was not ejected');
    check(await changes() === '[["eject","maker/big-27b"]]', 'Backend calls: ' + await changes());

    // 7. Load… uses the ask-first Load dialog.
    press(row('Coder 14B'), 'Load…');
    const load = document.getElementById('loadDialog');
    await waitFor(() => load.open, 'Load did not ask first');
    check(document.getElementById('loadTitle').textContent === 'Load Coder 14B?', 'Load title: ' + document.getElementById('loadTitle').textContent);
    check(document.getElementById('loadKept').textContent.includes('Tiny 1.5B'), 'The dialog does not say Tiny stays loaded');
    load.querySelector('[type=submit]').click();
    await waitFor(() => row('Coder 14B').textContent.includes('Loaded'), 'Coder 14B did not load');
    check((await changes()).includes('["load","maker/coder-14b"]'), 'Backend calls: ' + await changes());

    // 8. The sidebar's session pick shows on Chat's row, and a new Chat default ends it.
    await post('/api/model', {model: 'maker/coder-14b', unload: []});
    press(document.getElementById('enginePage'), 'Check again');
    await waitFor(() => role('chat').textContent.includes('Picked in the sidebar for this session'), 'The session pick is not shown');
    modelOptions('chat').find(option => option.value === 'maker/tiny-1.5b').click();
    await waitFor(() => !role('chat').textContent.includes('picked in the sidebar'), 'The new Chat default did not end the session pick');

    // 9. LM Studio offline: a banner, and the saved choices stay.
    await post('/test-offline');
    press(document.getElementById('enginePage'), 'Check again');
    const banner = document.getElementById('engineOffline');
    await waitFor(() => !banner.hidden, 'No offline banner');
    check(banner.textContent.includes('didn’t answer'), 'Banner: ' + banner.textContent);
    check(picker('chat').disabled && picker('chat').textContent === 'Models unavailable',
      'The offline role picker was not disabled.');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
