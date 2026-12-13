// Run with the scratch server, its fake model and picker, and a temporary profile.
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
    const {project} = await post('project-create', {name: 'Study Planner'});
    const {id} = project;
    await post('project-resource-set', {id, kind: 'output_folder', action: 'pick'});
    await post('project-ask', {id, question: 'Draft a checklist.'});
    document.getElementById('navProjects').click();
    const item = '#projectsList button[data-project-id="' + id + '"]:enabled';
    await waitFor(() => document.querySelector(item), 'Project did not become available');
    document.querySelector(item).click();
    await waitFor(() => document.getElementById('projectThread').textContent.includes('A made-up answer.'),
      'Saved reply did not appear');
    const save = document.querySelector('#projectThread .project-file-save');
    check(save, 'Project reply is missing Save as file');
    await waitFor(() => !save.matches(':disabled'), 'Save as file did not become available');

    const dialog = document.getElementById('projectFileDialog');
    const name = document.getElementById('projectFileName');
    const preview = document.getElementById('projectFilePreview');
    const content = document.getElementById('projectFileContents');
    const confirm = document.getElementById('projectFileConfirm');
    const destination = document.getElementById('projectFileDestination');

    async function showPreview(label){
      save.click();
      check(dialog.open, 'The project file dialog did not open');
      name.value = 'study-checklist.md';
      name.dispatchEvent(new Event('input', {bubbles: true}));
      preview.click();
      await waitFor(() => !confirm.disabled && !confirm.hidden && confirm.textContent === label,
        'Expected ' + label + ' confirmation');
      check(content.textContent === 'A made-up answer.', 'Preview did not show the saved reply');
      check(destination.textContent.endsWith('study-checklist.md'), 'Preview did not show the destination');
    }

    await showPreview('Create file');
    document.getElementById('projectFileCancel').click();
    check(!dialog.open, 'Cancel did not dismiss the file preview');
    await showPreview('Create file');
    confirm.click();
    await waitFor(() => !dialog.open, 'Create confirmation did not finish');
    await waitFor(() => !save.matches(':disabled'), 'Save as file did not re-enable');

    await showPreview('Replace file');
    confirm.click();
    await waitFor(() => !dialog.open, 'Replacement confirmation did not finish');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
