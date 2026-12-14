// Planner step 3 (user, 2026-12-14): the loaded model finds events and tasks in mail, shown as cards from the
// approved mockup. Nothing is added until a button is clicked. Run on the scratch server
// (docs/private/tools/run_page_test.py) at 1360x860 and 690x510: fake mail, fake vault and a fake model.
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
  const $ = id => document.getElementById(id);
  const token = document.querySelector('meta[name="study-token"]').content;
  const post = (path, body) => fetch('/api/' + path, {method: 'POST', body: JSON.stringify(body || {}),
    headers: {'Content-Type': 'application/json', 'X-Study-Token': token}}).then(response => response.json());
  const cards = () => [...document.querySelectorAll('#plannerFound .find')];
  const open = () => cards().filter(card => !card.classList.contains('done'));

  try {
    await post('planner-account-connect', {kind: 'icloud', address: 'someone@icloud.example', password: 'abcd-efgh-ijkl-mnop'});
    $('navPlanner').click();
    check($('plannerFindings') && /nothing is added until you click/i.test($('plannerFindings').textContent),
      'The panel does not say nothing is added without a click');

    // Find: the model reads both messages; one card each, with the mail's own words quoted.
    await waitFor(() => !$('plannerFind').disabled, 'Find events and tasks is not ready');
    $('plannerFind').click();
    await waitFor(() => open().length === 2, 'The two suggestions did not appear');
    const lab = open().find(card => card.textContent.includes('Lab 6 report'));
    check(lab && lab.textContent.includes('Prof. Rivera') && lab.textContent.includes('Fri, Dec 18'), 'The Lab 6 card is incomplete');
    check(lab.querySelector('.quote')?.textContent.includes('Lab 6 is due Friday'), 'The quote from the mail is missing');
    check(!document.querySelectorAll('#plannerTasks li[data-id]').length, 'A task was added without a click');

    // Make a task: it joins the task list with a reminder, and the card shows it was added.
    [...lab.querySelectorAll('button')].find(button => button.textContent === 'Make a task').click();
    await waitFor(() => document.querySelectorAll('#plannerTasks li[data-id]').length === 1, 'Make a task added nothing');
    check($('plannerTasks').textContent.includes('Lab 6 report') && $('plannerTasks').textContent.includes('1 day before'),
      'The task has no reminder');
    await waitFor(() => cards().some(card => card.classList.contains('done') && /Added/.test(card.textContent)),
      'The card does not show it was added');

    // Dismiss the other one: nothing is added.
    [...open()[0].querySelectorAll('button')].find(button => button.textContent === 'Dismiss').click();
    await waitFor(() => !open().length, 'Dismiss did not hide the card');
    check(document.querySelectorAll('#plannerTasks li[data-id]').length === 1, 'Dismiss added a task');

    // Finding again reads nothing new.
    $('plannerFind').click();
    await waitFor(() => /No new mail/.test($('plannerFindStatus').textContent), 'A second scan read mail again');

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
