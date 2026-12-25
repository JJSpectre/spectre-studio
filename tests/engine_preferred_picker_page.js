(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);
  const byId = id => document.getElementById(id);
  const card = role => document.querySelector('#engineRoles [data-role="' + role + '"]');
  const trigger = role => card(role)?.querySelector('.add-pref button[popovertarget]');
  const order = role => [...card(role).querySelectorAll('.prefs li b')].map(node => node.textContent.trim());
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
      headers: {'Content-Type':'application/json', 'X-Study-Token':token},
      body: JSON.stringify(body),
    });
    check(response.ok, path + ' returned HTTP ' + response.status);
    return response.json();
  }

  async function open(role) {
    const button = trigger(role);
    check(button && !button.disabled, 'Missing searchable Add a model for ' + role +
      (card(role).querySelector('.add-pref select') ? ' (native select is still present).' : '.'));
    button.click();
    const menu = byId(button.getAttribute('popovertarget'));
    const search = await waitFor(() => menu?.matches(':popover-open') &&
      menu.querySelector('input[type="search"]'), 'Search did not open for ' + role + '.');
    check(document.activeElement === search, 'Search did not receive keyboard focus.');
    return {menu, search};
  }

  function available(search) {
    return [...byId(search.getAttribute('aria-controls')).querySelectorAll('[role="option"]')]
      .filter(option => !option.disabled && option.getAttribute('aria-disabled') !== 'true')
      .map(option => option.value);
  }

  function searchFor(search, value) {
    search.value = value;
    search.dispatchEvent(new Event('input', {bubbles:true}));
  }

  function enter(search) {
    search.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true}));
  }

  try {
    const initial = await post('/api/engine');
    const big = 'maker/big-27b', coder = 'maker/coder-14b', tiny = 'maker/tiny-1.5b';
    check(initial.backend.online && initial.models.some(model => model.id === tiny && model.keep_loaded) &&
      initial.models.some(model => model.id === coder && model.state === 'not-loaded') &&
      initial.models.some(model => model.id === big && model.vision === true),
      'The fake Engine fixture does not have the expected three models.');

    await post('/api/engine-role', {role:'planner', model:'auto'});
    await post('/api/engine-role', {role:'image', model:'auto'});
    byId('navEngine').click();
    await waitFor(() => card('planner')?.querySelector('.prefs') && card('image')?.querySelector('.prefs'),
      'The Automatic preferred-order lists did not appear.');

    const planner = await open('planner');
    check(available(planner.search).sort().join() === [big, coder].sort().join(),
      'The empty Planner list must offer both eligible models and exclude Keep Loaded.');
    searchFor(planner.search, 'no-such-model');
    await waitFor(() => !available(planner.search).length && /no matching models/i.test(planner.menu.innerText),
      'A search with no matches did not show an empty state.');
    enter(planner.search);
    check(order('planner').length === 0, 'Enter added a model from an empty result.');
    searchFor(planner.search, 'bIg 27B');
    await waitFor(() => available(planner.search).join() === big, 'Case-insensitive search did not isolate Big 27B.');
    enter(planner.search);
    await waitFor(() => order('planner').join() === 'Big 27B', 'Big 27B was not added via the keyboard.');

    check(document.activeElement === trigger('planner'), 'Adding the first model lost keyboard focus.');
    const second = await open('planner');
    check(available(second.search).join() === coder, 'An already-listed model or a Keep Loaded model was still addable.');
    searchFor(second.search, 'cOdEr');
    enter(second.search);
    await waitFor(() => order('planner').join() === 'Big 27B,Coder 14B',
      'Adding Coder 14B did not append it after the existing model.');
    check(trigger('planner')?.disabled, 'Add a model remained enabled with no eligible options left.');
    check(document.activeElement === card('planner').querySelector('.engine-role-model'),
      'Keyboard focus did not move to the role picker when Add a model became disabled.');

    const image = await open('image');
    check(available(image.search).join() === big, 'The Image role offered an ineligible model.');
    image.search.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
    check(!image.menu.matches(':popover-open') && document.activeElement === trigger('image'),
      'Escape did not close the menu and return focus.');

    const saved = await post('/api/engine');
    check(saved.preferred.planner.join() === [big, coder].join() && saved.preferred.image.length === 0,
      'Engine did not persist the expected preferred order.');
    check((await post('/test-calls')).changes.length === 0,
      'Editing preferred order loaded or ejected a fake model.');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
