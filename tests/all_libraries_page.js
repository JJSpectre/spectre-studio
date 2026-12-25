// Search all libraries at once (user, 2026-12-14): "All libraries" is the first choice and the default in Chat and on the
// Dashboard, and is offered in Code and a project's notes library. The Libraries page doesn't list it.
// Run with FAKE_MODELS=engine (its index has one made-up course) on the scratch server (docs/private/tools/run_page_test.py) at 1360x860 and 690x510.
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
  const $ = id => document.getElementById(id);
  const token = document.querySelector('meta[name="study-token"]').content;
  const post = (path, body) => fetch(path, {method: 'POST', body: JSON.stringify(body || {}),
    headers: {'Content-Type': 'application/json', 'X-Study-Token': token}}).then(response => response.json());

  // What Chat asks with, without waiting for an answer.
  const asked = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const path = new URL(typeof input === 'string' ? input : input.url, location.href).pathname;
    if (path === '/api/ask') {
      asked.push(JSON.parse(init.body));
      return new Response(JSON.stringify({error: 'Not asked in this test.'}), {status: 400});
    }
    return originalFetch.call(window, input, init);
  };

  try {
    // Chat: All libraries comes first and is chosen, searching every course.
    await waitFor(() => $('library').options.length > 1, 'Chat never listed its libraries');
    check($('library').options[0].textContent === 'All libraries', 'All libraries is not the first choice');
    check($('library').value === 'all', 'All libraries is not chosen by default');
    check($('scope').value === 'library:all', 'Chat does not search every course by default');
    check([...$('scope').options].some(option => option.value === 'course:Made-up course'),
      'A course can no longer be picked under All libraries');
    check($('title').textContent.includes('All libraries'), 'The title does not say All libraries');
    check(/1 indexed file/.test($('courseStats').textContent), 'The counts are not for every course');

    $('navChat').click();
    $('source').value = 'notes';
    $('source').dispatchEvent(new Event('change', {bubbles: true}));
    $('question').value = 'Anything at all?';
    $('question').dispatchEvent(new Event('input', {bubbles: true}));
    $('question').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await waitFor(() => asked.length, 'Chat did not ask');
    check(asked[0].scope === 'library:all', 'Chat did not ask with All libraries');

    // Picking a course still narrows the search.
    $('scope').value = 'course:Made-up course';
    $('scope').dispatchEvent(new Event('change', {bubbles: true}));
    check($('library').value === 'all' && $('title').textContent.includes('Made-up course'), 'Picking a course did not narrow');

    // Dashboard: All libraries is offered first.
    check($('homeLibrary').options[0]?.value === 'all', 'The Dashboard does not offer All libraries');

    // Code: All libraries is offered with "Use my notes".
    check([...$('codeLibrary').options].some(option => option.value === 'all' && option.textContent === 'All libraries'),
      'Code does not offer All libraries');

    // A project's notes library comes from the server, All libraries first.
    const project = (await post('/api/project-create', {name: 'All libraries page test'})).project.id;
    const resources = await post('/api/project-resources', {id: project});
    check(resources.libraries[0].id === 'all', 'Projects do not offer All libraries');

    // The Libraries page lists only real libraries.
    check(!document.querySelector('#librariesPage [data-id="all"]') &&
      ![...document.querySelectorAll('#librariesPage h3')].some(h => h.textContent === 'All libraries'),
      'The Libraries page shows All libraries as a library');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
