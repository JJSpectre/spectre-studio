// Automatic models M6 (user, 2026-12-14), from the approved mockup (docs/private/mockups/mockup-auto-models.html).
// Inject as /test.js on a scratch server started with FAKE_MODELS=engine: made-up models Big 27B (vision,
// tools, loaded), Coder 14B (tools, not loaded) and Tiny 1.5B (loaded, Keep loaded). Run at 1360x860 and
// 690x510. The Engine page has five roles, each with Automatic, and an Automatic role has a preferred order
// the user edits with Add, up, down and remove. Choosing and ordering load and unload nothing.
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
  const $ = id => document.getElementById(id);
  const sent = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const request = new Request(input, init);
    const path = new URL(request.url).pathname;
    if (/^\/api\/(engine-role|engine-preferred|model-load|model-eject|model-warm)$/.test(path)) {
      sent.push([path, await request.clone().json()]);
    }
    return originalFetch.call(window, input, init);
  };
  const card = role => document.querySelector(`#engineRoles [data-role="${role}"]`);
  const order = role => [...card(role).querySelectorAll('.prefs li b')].map(node => node.textContent);
  const add = role => card(role).querySelector('.add-pref button[popovertarget]');
  function addOptions(role) {
    const trigger = add(role);
    const menu = $(trigger.getAttribute('popovertarget'));
    if (!menu.matches(':popover-open')) trigger.click();
    return [...menu.querySelectorAll('[role=option]')];
  }
  const picker = role => card(role).querySelector('.engine-role-model');
  function roleOptions(role) {
    const trigger = picker(role);
    trigger.click();
    return [...$(trigger.getAttribute('popovertarget')).querySelectorAll('[role=option]')];
  }
  const button = (role, label) => card(role).querySelector(`button[aria-label="${label}"]`);

  try {
    $('navEngine').click();
    await waitFor(() => card('chat') && card('hard'), 'The role cards did not appear');
    const roles = [...document.querySelectorAll('#engineRoles .role-card')].map(node => node.dataset.role);
    check(roles.join() === 'chat,image,code,planner,hard', 'The roles are ' + roles.join());
    for (const role of roles) {
      const first = roleOptions(role)[0];
      check(first.value === 'auto' && first.querySelector('.model-option-name').textContent === 'Automatic', role + ' has no Automatic choice first');
    }
    check(!document.querySelector('#engineRoles .prefs'), 'A preferred order shows before any role is Automatic');

    // Planner becomes Automatic: its preferred order appears, empty, with a note saying what to do.
    roleOptions('planner')[0].click();
    await waitFor(() => card('planner').querySelector('.prefs'), 'Automatic did not show a preferred order');
    check(picker('planner').value === 'auto', 'The picker does not show Automatic');
    check(/Add a model/.test(card('planner').textContent), 'An empty list does not say to add a model');

    addOptions('planner').find(option => option.value === 'maker/coder-14b').click();
    await waitFor(() => order('planner').join() === 'Coder 14B', 'Adding Coder did not list it');
    const remaining = addOptions('planner');
    check(!remaining.some(option => option.value === 'maker/coder-14b'), 'A listed model can be added again');
    check(!remaining.some(option => option.value === 'maker/tiny-1.5b'), 'A Keep loaded model can be added');
    remaining.find(option => option.value === 'maker/big-27b').click();
    await waitFor(() => order('planner').join() === 'Coder 14B,Big 27B', 'Adding Big did not list it second');
    check(button('planner', 'Move Coder 14B up').disabled && button('planner', 'Move Big 27B down').disabled,
      'The ends of the list can still move past the end');
    button('planner', 'Move Big 27B up').click();
    await waitFor(() => order('planner').join() === 'Big 27B,Coder 14B', 'Moving Big up did not reorder');
    button('planner', 'Remove Coder 14B').click();
    await waitFor(() => order('planner').join() === 'Big 27B', 'Removing Coder did not take it off');
    check(/Now: Big 27B/.test(card('planner').textContent), 'The card does not say which model Automatic uses now');

    // Image questions only offers models that read images.
    roleOptions('image')[0].click();
    await waitFor(() => add('image'), 'Image questions did not show its list');
    const offered = addOptions('image').map(option => option.value);
    check(offered.join() === 'maker/big-27b', 'Image questions offers ' + offered.join());

    // The memory line says what's loaded against what fits.
    await waitFor(() => $('engineFit') && !$('engineFit').hidden, 'The memory line did not show');
    check(/, of [\d.]+ GB for models|memory budget is unavailable/.test($('engineFit').textContent), 'The memory line has no total');

    const saved = sent.filter(([path]) => path === '/api/engine-preferred').map(([, body]) => body.models.join());
    check(saved.join('|') === 'maker/coder-14b|maker/coder-14b,maker/big-27b|maker/big-27b,maker/coder-14b|maker/big-27b',
      'The saved orders were ' + saved.join('|'));
    check(!sent.some(([path]) => /model-(load|eject)/.test(path)), 'Choosing or ordering loaded or unloaded a model');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
