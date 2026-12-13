// Run with the scratch server and its fake picker and model.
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

  try {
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
    const {project} = await post('project-create', {name: 'Study Planner'});
    await post('project-resource-set', {id: project.id, kind: 'read_folder', action: 'pick'});
    document.getElementById('navProjects').click();
    const selector = '#projectsList button[data-project-id="' + project.id + '"]:enabled';
    await waitFor(() => document.querySelector(selector), 'Project did not appear');
    document.querySelector(selector).click();
    const path = document.getElementById('projectReadPath');
    check(path, 'Project file input is missing');
    const question = document.getElementById('projectQuestion');
    const send = document.getElementById('projectSend');
    await waitFor(() => !path.matches(':disabled') && !question.disabled,
      'Approved project folder did not enable attachment');

    path.value = 'big.py';
    question.value = 'Explain the values in this file.';
    question.dispatchEvent(new Event('input', {bubbles: true}));
    send.click();
    const thread = document.getElementById('projectThread');
    await waitFor(() => thread.querySelector('.project-turn-sources')?.textContent.includes('big.py'),
      'The reply did not show its file reference');
    const {transcript} = await post('project-history', {id: project.id});
    check(transcript.length === 1 && transcript[0].sources[0].name === 'big.py',
      'The saved transcript did not include the file reference');

    document.getElementById('navDashboard').click();
    document.getElementById('navProjects').click();
    await waitFor(() => thread.querySelector('.project-turn-sources')?.textContent.includes('big.py'),
      'Reopening the project did not restore the file reference');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
