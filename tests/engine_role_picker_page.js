(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);
  const byId = id => document.getElementById(id);
  const label = node => node?.textContent.trim();
  const card = role => document.querySelector('#engineRoles [data-role="' + role + '"]');
  const check = (condition, message) => { if (!condition) throw new Error(message); };

  async function waitFor(predicate, message) {
    const deadline = performance.now() + 6000;
    while (performance.now() < deadline) {
      const value = predicate();
      if (value) return value;
      await new Promise(resolve => setTimeout(resolve, 30));
    }
    throw new Error(message);
  }

  async function post(path, body = {}) {
    const token = document.querySelector('meta[name="study-token"]').content;
    const response = await fetch(path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Study-Token': token},
      body: JSON.stringify(body),
    });
    check(response.ok, path + ' returned HTTP ' + response.status);
    return response.json();
  }

  const trigger = role => card(role)?.querySelector('button[popovertarget]');
  function options(search) {
    return [...byId(search.getAttribute('aria-controls')).querySelectorAll('[role="option"]')];
  }

  async function open(role) {
    const button = trigger(role);
    check(button && !button.disabled, 'Missing enabled searchable picker for ' + role +
      (card(role)?.querySelector('select') ? ' (native select is still present).' : '.'));
    button.click();
    const menu = byId(button.getAttribute('popovertarget'));
    const search = await waitFor(() => menu?.matches(':popover-open') &&
      menu.querySelector('input[type="search"]'), 'Search did not open for ' + role + '.');
    check(document.activeElement === search, 'Search did not receive keyboard focus for ' + role + '.');
    return {menu, search};
  }

  async function selectKeyboard(role, query, expected) {
    const {search} = await open(role);
    search.value = query;
    search.dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => options(search).length === 1 && label(options(search)[0]).includes(expected),
      'Search did not filter to ' + expected + '.');
    search.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await waitFor(() => label(trigger(role)).includes(expected), 'Keyboard selection did not show ' + expected + '.');
  }

  try {
    const initial = await post('/api/engine');
    check(initial.backend.online && initial.roles.chat.model === 'maker/big-27b' &&
      initial.models.some(model => model.id === 'maker/coder-14b' && model.state === 'not-loaded'),
      'The fake Engine fixture is missing its loaded Chat default or unloaded candidate.');
    byId('navEngine').click();
    await waitFor(() => card('chat') && card('image'), 'Engine role cards did not appear.');

    const {menu, search} = await open('chat');
    check(label(menu.querySelector('.model-location')) === 'Fake Runtime on this PC', 'The picker did not identify the backend.');
    // Saving a role loads nothing, so Engine never says that a pick asks before loading.
    const lines = options(search).map(item => label(item.querySelector('.model-scope')));
    check(lines.includes('14B · Not loaded') && lines.includes('1.5B · Loaded · Keep Loaded') &&
      !lines.some(line => /asks/.test(line)) && lines.every(Boolean), 'Engine rows say: ' + lines.join(' | '));
    check(options(search).some(item => label(item).includes('Automatic')), 'Automatic was missing.');
    menu.hidePopover();

    await selectKeyboard('chat', 'cOdEr', 'Coder 14B');
    check(document.activeElement === trigger('chat'), 'Saving a role lost keyboard focus.');
    const saved = await post('/api/engine');
    check(saved.roles.chat.model === 'maker/coder-14b' && saved.roles.chat.source === 'saved',
      'The Chat default did not persist through the Engine API.');
    check(!byId('loadDialog').open, 'Saving the unloaded role default opened a load dialog.');

    await selectKeyboard('chat', 'automatic', 'Automatic');
    const automatic = await post('/api/engine');
    check(automatic.roles.chat.source === 'auto', 'Automatic did not persist as the Chat role.');

    const image = await open('image');
    check(options(image.search).some(item => label(item).includes('Big 27B')), 'The vision model was missing.');
    check(!options(image.search).some(item => label(item).includes('Coder 14B') &&
      !item.disabled && item.getAttribute('aria-disabled') !== 'true'),
      'A model without reported vision was selectable for Image questions.');
    check(/vision/i.test(label(options(image.search).find(item => label(item).includes('Coder 14B')).querySelector('.model-scope'))),
      'Image questions does not say why Coder 14B is unavailable.');
    image.menu.hidePopover();

    const calls = await post('/test-calls');
    check(calls.changes.length === 0, 'Saving Engine role options loaded or ejected a fake model.');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
