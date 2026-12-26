// Planner step 1 (user, 2026-12-14): a Planner page with tasks and reminders, from the approved mockup
// (docs/private/mockups/mockup-planner.html). Run on the scratch server (docs/private/tools/run_page_test.py)
// at 1360x860 and 690x510. Its profile is a scratch folder, so the tasks are made up and thrown away.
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
  const rows = () => [...document.querySelectorAll('#plannerTasks li[data-id]')];
  const shown = node => node && node.checkVisibility();
  function type(input, text) {
    input.value = text;
    input.dispatchEvent(new Event('input', {bubbles: true}));
  }
  function choose(select, value) {
    select.value = value;
    select.dispatchEvent(new Event('change', {bubbles: true}));
  }
  const enter = input => input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));

  try {
    // The Planner is in the sidebar, under Libraries.
    const nav = $('navPlanner');
    check(nav && nav.previousElementSibling === $('navLibraries'), 'Planner is not in the sidebar under Libraries');
    nav.click();
    check($('shell').dataset.page === 'plannerPage' && nav.getAttribute('aria-current') === 'page',
      'Planner did not open');
    await waitFor(() => $('plannerEmpty') && shown($('plannerEmpty')), 'No empty list shown');

    // A reminder needs a date and time: the server's message is shown.
    type($('plannerTitle'), 'Statistics quiz 5');
    choose($('plannerRemind'), '60');
    $('plannerAdd').requestSubmit();
    await waitFor(() => /date and time/.test($('plannerStatus').textContent), 'No message for a reminder without a time');
    check(!rows().length, 'A task was added without a time for its reminder');

    // Add with a time and a reminder, by pressing Enter like a user.
    type($('plannerDue'), '2026-12-15T15:00');
    $('plannerDue').dispatchEvent(new Event('change', {bubbles: true}));
    enter($('plannerTitle'));
    await waitFor(() => rows().length === 1, 'The task was not added');
    const row = rows()[0];
    check(row.textContent.includes('Statistics quiz 5'), 'The task title is missing');
    check(row.textContent.includes('Tue, Dec 15') && row.textContent.includes('3:00 PM'), 'The due time is missing');
    check(row.textContent.includes('1 hour before'), 'The reminder is not shown');
    check($('plannerTitle').value === '' && !shown($('plannerEmpty')), 'The form was not cleared after adding');

    // An undated task goes after dated ones.
    type($('plannerTitle'), 'Read chapter 9');
    type($('plannerDue'), '');
    choose($('plannerRemind'), '');
    enter($('plannerTitle'));
    await waitFor(() => rows().length === 2, 'The second task was not added');
    check(rows()[1].textContent.includes('Read chapter 9'), 'The undated task is not last');

    // Tick the first task: it is done, struck through and moves to the end.
    rows()[0].querySelector('input[type=checkbox]').click();
    await waitFor(() => rows()[1]?.classList.contains('ticked'), 'Ticking did not mark the task done');
    check(rows()[1].textContent.includes('Statistics quiz 5'), 'The finished task did not move to the end');

    // Delete it.
    rows()[1].querySelector('button.task-delete').click();
    await waitFor(() => rows().length === 1, 'The task was not deleted');

    // Saved: opening the page again lists what's left.
    $('navDashboard').click();
    $('navPlanner').click();
    await waitFor(() => rows().length === 1 && rows()[0].textContent.includes('Read chapter 9'), 'Tasks were not saved');

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
