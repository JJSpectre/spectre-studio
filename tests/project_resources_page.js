// Run with the scratch server, its native picker stub, and a temporary profile.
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

  const token = document.querySelector('meta[name="study-token"]').content;
  async function post(path, data) {
    const response = await fetch('/api/' + path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Study-Token': token},
      body: JSON.stringify(data),
    });
    check(response.ok, path + ' returned ' + response.status);
    return response.json();
  }

  try {
    const {project: first} = await post('project-create', {name: 'Study Planner'});
    const {project: second} = await post('project-create', {name: 'Lab Report'});
    document.getElementById('navProjects').click();

    const page = document.getElementById('projectsPage');
    const byId = id => document.getElementById(id);
    const read = byId('projectPickRead'), output = byId('projectPickOutput');
    check(read && output, 'Projects is missing its folder controls');

    async function open(project) {
      const selector = '#projectsList button[data-project-id="' + project.id + '"]:enabled';
      await waitFor(() => page.querySelector(selector), 'Project button did not become available');
      page.querySelector(selector).click();
      await waitFor(() => byId('projectTitle').textContent === project.name &&
        !read.matches(':disabled'), 'Project resources did not load');
    }

    await open(first);
    read.click();
    await waitFor(() => !byId('projectClearRead').hidden && !output.matches(':disabled'),
      'Read folder did not appear');
    output.click();
    await waitFor(() => !byId('projectClearOutput').hidden && !output.matches(':disabled'),
      'Output folder did not appear');
    const {resources} = await post('project-resources', {id: first.id});
    check(resources.read_folder && resources.output_folder, 'The two folder settings were not saved');

    await open(second);
    check(byId('projectClearRead').hidden && byId('projectClearOutput').hidden,
      'Another project displayed the saved folders');
    await open(first);
    check(byId('projectReadFolder').textContent === resources.read_folder &&
      byId('projectOutputFolder').textContent === resources.output_folder,
      'Reopening the project did not restore the saved folders');

    byId('projectClearOutput').click();
    await waitFor(() => byId('projectClearOutput').hidden, 'Output folder did not clear');
    const {resources: updated} = await post('project-resources', {id: first.id});
    check(!updated.output_folder && updated.read_folder === resources.read_folder,
      'Clearing the output folder did not preserve the read folder');
    check(page.scrollWidth <= page.clientWidth + 1, 'Projects has horizontal overflow');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
