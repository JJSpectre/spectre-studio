// Run with the scratch server and a fresh temporary LOCALAPPDATA.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }

  async function waitFor(predicate, message) {
    const deadline = performance.now() + 15000;
    while (!predicate()) {
      check(performance.now() < deadline, message);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }

  const originalFetch = window.fetch;
  const requests = [];
  window.fetch = function (resource, options) {
    if (options?.method === 'POST' &&
        ['/api/projects', '/api/project-create', '/api/project-open'].includes(resource)) {
      requests.push({path: resource, body: JSON.parse(options.body)});
    }
    return originalFetch.apply(this, arguments);
  };

  try {
    const nav = document.getElementById('navProjects');
    check(nav?.parentElement.id === 'chatSectionNav', 'Projects is missing from Chat');
    nav.click();

    const page = document.getElementById('projectsPage');
    check(page && nav.getAttribute('aria-current') === 'page', 'Projects did not open');
    const list = page.querySelector('#projectsList');
    const form = page.querySelector('#projectCreateForm');
    const name = form.querySelector('input');
    const create = form.querySelector('button[type="submit"]');
    const title = page.querySelector('#projectTitle');
    const projectButton = label => [...list.querySelectorAll('button[data-project-id]')]
      .find(button => button.textContent.trim() === label);

    const token = document.querySelector('meta[name="study-token"]').content;
    async function savedProjects() {
      const response = await originalFetch.call(window, '/api/projects', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-Study-Token': token},
        body: '{}',
      });
      check(response.ok, 'Could not read persisted projects');
      return (await response.json()).projects;
    }

    await waitFor(() => requests.some(request => request.path === '/api/projects'),
      'Opening Projects did not request the list');
    check((await savedProjects()).length === 0, 'The scratch profile is not empty');

    async function add(label) {
      name.value = label;
      name.dispatchEvent(new Event('input', {bubbles: true}));
      await waitFor(() => !create.disabled, 'Create project did not become available');
      create.click();
      await waitFor(() => projectButton(label), 'Created project did not appear in the list');
      const saved = (await savedProjects()).find(project => project.name === label);
      check(saved && projectButton(label).dataset.projectId === saved.id,
        'The project list entry does not match the saved project');
      return saved;
    }

    const first = await add('Study Planner');
    const second = await add('Lab Report');
    check(first.id !== second.id && (await savedProjects()).length === 2,
      'Two distinct projects were not saved');

    document.getElementById('navDashboard').click();
    nav.click();
    await waitFor(() => projectButton(first.name) && projectButton(second.name),
      'The saved projects were missing after navigating back');

    for (const project of [first, second]) {
      await waitFor(() => projectButton(project.name)?.matches(':enabled'),
        'The saved project button did not become available');
      const start = requests.length;
      projectButton(project.name).click();
      await waitFor(() => requests.slice(start).some(request =>
        request.path === '/api/project-open' && request.body.id === project.id),
      'Clicking the project did not request its saved ID');
      await waitFor(() => title.textContent.trim() === project.name,
        'The selected project name did not appear');
    }

    const sections = [...page.querySelectorAll('h2')].map(heading => heading.textContent.trim());
    check(sections.includes('Conversation') && sections.includes('Files and notes'),
      'The project detail layout is missing its sections');
    check(page.scrollWidth <= page.clientWidth + 1, 'Projects has horizontal overflow');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
