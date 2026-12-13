// Run with the scratch server, its fake model, and a fresh temporary LOCALAPPDATA.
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
  async function post(path, data = {}) {
    const response = await fetch('/api/' + path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Study-Token': token},
      body: JSON.stringify(data),
    });
    check(response.ok, path + ' returned ' + response.status);
    return response.json();
  }

  try {
    const {projects} = await post('projects');
    check(projects.length === 0, 'The scratch profile is not empty');
    const {project: first} = await post('project-create', {name: 'Study Planner'});
    const {project: second} = await post('project-create', {name: 'Lab Report'});

    document.getElementById('navProjects').click();
    const page = document.getElementById('projectsPage');
    const title = page.querySelector('#projectTitle');

    async function open(project) {
      const selector = '#projectsList button[data-project-id="' + project.id + '"]';
      await waitFor(() => page.querySelector(selector + ':enabled'),
        project.name + ' did not appear in the project list');
      page.querySelector(selector).click();
      await waitFor(() => title.textContent.trim() === project.name,
        project.name + ' did not open');
    }

    await open(first);
    const form = page.querySelector('#projectConversationForm');
    check(form, 'Project conversation composer is missing');
    const question = form.querySelector('textarea');
    const send = form.querySelector('button[type="submit"]');
    const thread = page.querySelector('#projectThread');
    const prompt = 'Give me a checklist for Friday.';
    const answer = 'A made-up answer.';

    await waitFor(() => !question.disabled, 'The first project conversation did not load');
    question.value = prompt;
    question.dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => !send.disabled, 'Project Send did not become available');
    send.click();

    await waitFor(() => question.value === '' && thread.textContent.includes(answer),
      'The model reply did not appear in the project');
    check(thread.textContent.includes(prompt), 'The question did not appear with the reply');
    const {transcript} = await post('project-history', {id: first.id});
    check(transcript.length === 1 && transcript[0].question === prompt &&
      transcript[0].answer === answer, 'The project did not save the displayed exchange');

    await open(second);
    await waitFor(() => !question.disabled, 'The second project conversation did not load');
    check(!thread.textContent.includes(prompt) && !thread.textContent.includes(answer),
      'The first project conversation appeared in the second project');

    await open(first);
    await waitFor(() => !question.disabled && thread.textContent.includes(prompt) &&
      thread.textContent.includes(answer), 'Reopening the first project did not restore its conversation');
    check(page.scrollWidth <= page.clientWidth + 1, 'Projects has horizontal overflow');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
