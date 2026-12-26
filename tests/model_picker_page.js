// Run on the scratch page server with FAKE_MODELS=engine at 1360x860 and 690x510.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }

  async function waitFor(predicate, message, timeout = 5000) {
    const deadline = performance.now() + timeout;
    while (performance.now() < deadline) {
      const value = predicate();
      if (value) return value;
      await new Promise(resolve => setTimeout(resolve, 25));
    }
    throw new Error(message);
  }

  const token = document.querySelector('meta[name="study-token"]').content;
  async function post(path) {
    const response = await fetch(path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Study-Token': token},
      body: '{}',
    });
    check(response.ok, path + ' returned HTTP ' + response.status);
    return response.json();
  }

  const visible = element => Boolean(element?.getClientRects().length);
  const label = trigger =>
    (trigger.selectedOptions?.[0]?.textContent ?? trigger.textContent).trim();
  const load = document.getElementById('loadDialog');

  async function checkPicker({page, nav, control, status, scopeField}) {
    const before = await post(status);
    check(before.online && before.model === 'maker/big-27b',
      page + ': the scratch fixture must start with Big 27B selected');
    check(before[scopeField] === false,
      page + ': the scratch fixture must start without an override');

    document.getElementById(nav).click();
    const trigger = await waitFor(() => {
      const element = document.getElementById(control);
      return visible(element) && !element.disabled && label(element).includes('Big 27B') && element;
    }, page + ': the existing picker did not show the fixture selection');

    trigger.click();
    const search = await waitFor(() => {
      return [...document.querySelectorAll('input[type="search"][aria-label="Search models"]')].find(visible);
    }, page + ': opening Model did not show a Search models field', 1800);
    check(document.activeElement === search, page + ': search is not focused on open');

    const list = document.getElementById(search.getAttribute('aria-controls'));
    check(list?.getAttribute('role') === 'listbox', page + ': search does not identify its model list');
    const popup = search.closest('[popover]');
    check(popup, page + ': search is missing its picker popover');

    const options = () => [...list.querySelectorAll('[role="option"]')].filter(visible);
    const option = name => options().find(item => item.textContent.includes(name));
    const clear = () => [...popup.querySelectorAll('button')].find(button =>
      visible(button) && (button.getAttribute('aria-label') || button.textContent).trim() === 'Clear');
    const type = value => {
      search.value = value;
      search.dispatchEvent(new Event('input', {bubbles: true}));
    };
    await waitFor(() => option('Big 27B') && option('Coder 14B') && option('Tiny 1.5B'),
      page + ': the installed fixture models did not appear');
    const compactFacts = item => [...item.querySelector('.model-option-facts').children]
      .map(fact => fact.textContent).join(' ');
    check(compactFacts(option('Big 27B')) === 'VIS TOOL' && compactFacts(option('Coder 14B')) === 'TOOL',
      page + ': rows should show short supported capability codes');
    // Each row says whether the model is loaded, and what picking it does.
    const line = name => option(name).querySelector('.model-scope')?.textContent;
    check(line('Big 27B') === (page === 'Chat' ? 'Loaded · Chat default' : 'Loaded'), page + ': Big says ' + line('Big 27B'));
    check(line('Coder 14B') === 'Not loaded · asks before loading', page + ': Coder says ' + line('Coder 14B'));
    check(line('Tiny 1.5B') === 'Loaded · Keep Loaded', page + ': Tiny says ' + line('Tiny 1.5B'));
    // The backend may use a linked computer without saying so, so the heading names the backend.
    check(popup.querySelector('.model-location').textContent === 'Fake Runtime on this PC', page + ': wrong heading');
    const menuBox = popup.getBoundingClientRect(), triggerBox = trigger.getBoundingClientRect();
    check(menuBox.top >= triggerBox.bottom - 1 && menuBox.bottom <= innerHeight, page + ': the menu covers its button or leaves the window');
    check(innerHeight < 620 || list.scrollHeight <= list.clientHeight, page + ': the short list scrolls');

    type('no-matching-model');
    await waitFor(() => options().length === 0 && popup.innerText.includes('No matching models'),
      page + ': a search with no matches did not show its empty state');
    const clearSearch = await waitFor(clear, page + ': there is no Clear search action');
    clearSearch.click();
    await waitFor(() => search.value === '' && option('Big 27B') && option('Coder 14B') && option('Tiny 1.5B'),
      page + ': clearing the query did not restore the model list');

    type('cOdEr');
    await waitFor(() => options().length === 1 && option('Coder 14B'),
      page + ': search did not narrow the list case-insensitively');
    check((await post('/test-calls')).changes.length === 0 && !load.open,
      page + ': opening or searching the picker triggered a load or eject');

    option('Coder 14B').click();
    await waitFor(() => load.open, page + ': choosing an unloaded model skipped confirmation');
    check(document.getElementById('loadTitle').textContent.includes('Coder 14B'),
      page + ': the Load dialog names a different model');
    const protectedModel = load.querySelector('input[value="maker/tiny-1.5b"]');
    check(protectedModel && !protectedModel.checked,
      page + ': the Keep Loaded fixture should start unchecked');
    check((await post('/test-calls')).changes.length === 0,
      page + ': selecting the unloaded model acted before confirmation');

    load.querySelector('.cancel').click();
    await waitFor(() => !load.open && label(document.getElementById(control)).includes('Big 27B'),
      page + ': cancel did not restore the existing selection');
    const after = await post(status);
    check(after.model === before.model && after[scopeField] === before[scopeField],
      page + ': cancel changed the effective model or saved scope');
    check((await post('/test-calls')).changes.length === 0,
      page + ': cancel triggered a load or eject');

    const help = [...document.querySelectorAll('button[aria-label="About this model"]')].find(visible);
    check(help, page + ': the current model is missing its help button');
    const details = document.getElementById(help.getAttribute('aria-controls'));
    help.focus();
    await waitFor(() => visible(details), page + ': keyboard focus did not open model help');
    check(details.textContent.includes('reads images') && details.textContent.includes('approved tools') &&
      details.textContent.includes('Loaded in Fake Runtime'), page + ': model help did not explain the codes and load state');
    help.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
    await waitFor(() => !visible(details) && document.activeElement === help,
      page + ': Escape did not close help and preserve focus');
    trigger.focus();
    help.dispatchEvent(new PointerEvent('pointerenter', {pointerType: 'mouse'}));
    await waitFor(() => visible(details), page + ': hovering did not open model help');
    help.dispatchEvent(new PointerEvent('pointerleave', {pointerType: 'mouse'}));
    await waitFor(() => !visible(details), page + ': model help did not dismiss after hover');
    help.click();
    await waitFor(() => visible(details), page + ': activating help did not open it');
    help.click();
    await waitFor(() => !visible(details), page + ': activating open help did not dismiss it');
    check((await post('/test-calls')).changes.length === 0, page + ': model help triggered a load or eject');
  }

  const failures = [];
  for (const fixture of [
    {page: 'Chat', nav: 'navChat', control: 'model', status: '/api/chat-models', scopeField: 'session'},
    {page: 'Code', nav: 'navCode', control: 'codeModel', status: '/api/code-model', scopeField: 'saved'},
  ]) {
    try {
      await checkPicker(fixture);
    } catch (error) {
      failures.push(error.message);
    } finally {
      if (load.open) load.querySelector('.cancel').click();
    }
  }

  try {
    // A saved Code model is marked in Code's list, and an unreadable state is never shown as loaded.
    const reply = await post('/api/code-model');
    const code = document.getElementById('codeModel');
    showCodeModels({...reply, saved: true, models: reply.models.map(model =>
      model.id === 'maker/coder-14b' ? {...model, state: ''} : model)});
    code.click();
    const lines = [...document.querySelectorAll('#codeModelResults .model-scope')].map(node => node.textContent);
    check(lines.includes('Loaded · Code default'), 'Code: the saved model is not marked: ' + lines.join(' | '));
    check(lines.includes('Load state unknown · asks before loading'), 'Code: unknown state: ' + lines.join(' | '));
  } catch (error) {
    failures.push(error.message);
  }

  result.textContent = failures.length ? 'FAIL: ' + failures.join(' | ') : 'PASS';
})();
