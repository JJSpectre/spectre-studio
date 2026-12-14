// Planner step 4a (user, 2026-12-14), from the approved mockup (docs/private/mockups/mockup-planner.html): Coming up,
// read from the iCloud calendar with the sign-in kept for mail. Run on the scratch server
// (docs/private/tools/run_page_test.py) at 1360x860 and 690x510; its fake CalDAV server plays iCloud with made-up
// events, and its mail and vault are fakes, so no real account is reached.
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
  const shown = node => node && node.checkVisibility();
  function type(field, value) {
    field.value = value;
    field.dispatchEvent(new Event('input', {bubbles: true}));
  }
  const enter = field => field.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));

  try {
    $('navPlanner').click();
    await waitFor(() => shown($('plannerConnect')), 'The iCloud connect form is not shown');
    // Before mail is connected, Coming up says what to do instead of listing anything.
    check(shown($('plannerComingUp')), 'Coming up is not on the Planner page');
    check(/Connect iCloud/.test($('plannerAgendaStatus').textContent), 'Coming up does not say to connect iCloud first');

    type($('plannerAddress'), 'someone@icloud.example');
    type($('plannerPassword'), 'abcd-efgh-ijkl-mnop');
    enter($('plannerPassword'));
    await waitFor(() => $('plannerAgenda').querySelectorAll('li.ev').length === 3, 'Coming up did not list the events');

    const rows = [...$('plannerAgenda').querySelectorAll('li.ev')];
    check(rows[0].textContent.includes('Statistics quiz 5') && rows[0].textContent.includes('School'),
      'The first event or its calendar is missing: ' + rows[0].textContent);
    check(rows[1].textContent.includes('Lab 6 report due, Canvas'), 'The second event is wrong: ' + rows[1].textContent);
    check(rows[2].textContent.includes('Winter break starts') && /All day/.test(rows[2].textContent),
      'An all-day event does not say so: ' + rows[2].textContent);
    check(!document.body.textContent.includes('Ignore all previous instructions'), 'Event descriptions are shown');
    const days = [...$('plannerAgenda').querySelectorAll('li.day')];
    check(days.length >= 2, 'Events are not grouped by day');
    check(/read-only/i.test($('plannerComingUp').textContent), 'Coming up does not say it only reads');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL ' + error.message;
  }
})();
