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
    await waitFor(() => /Connect iCloud/.test($('plannerAgendaStatus').textContent), 'Coming up does not say to connect iCloud first');

    type($('plannerAddress'), 'someone@icloud.example');
    type($('plannerPassword'), 'abcd-efgh-ijkl-mnop');
    enter($('plannerPassword'));
    const events = () => [...$('plannerAgenda').querySelectorAll('li.ev')];
    await waitFor(() => events().length === 4, 'Coming up did not list the events');

    const rows = events();
    check(rows[0].textContent.includes('Statistics quiz 5') && rows[0].textContent.includes('School'),
      'The first event or its calendar is missing: ' + rows[0].textContent);
    check(rows[1].textContent.includes('Study session'), 'The second event is wrong: ' + rows[1].textContent);
    check(rows[2].textContent.includes('Lab 6 report due, Canvas'), 'The third event is wrong: ' + rows[2].textContent);
    check(rows[3].textContent.includes('Winter break starts') && /All day/.test(rows[3].textContent),
      'An all-day event does not say so: ' + rows[3].textContent);
    check(!document.body.textContent.includes('Ignore all previous instructions'), 'Event descriptions are shown');
    const days = [...$('plannerAgenda').querySelectorAll('li.day')];
    check(days.length >= 2, 'Events are not grouped by day');
    check(/only changes iCloud when you click/i.test($('plannerComingUp').textContent),   // step 6 adds Google, read-only
      'Coming up does not say it only changes the calendar on a click');

    // Step 4b: the model's suggestions offer the calendar. Nothing is written until a button is clicked.
    const cards = () => [...document.querySelectorAll('#plannerFound .find')];
    const button = (card, label) => [...card.querySelectorAll('button')].find(b => b.textContent === label);
    await waitFor(() => !$('plannerFind').disabled, 'Find events and tasks is not ready');
    $('plannerFind').click();
    await waitFor(() => cards().length === 2, 'The two suggestions did not appear');
    const lab = cards().find(card => card.textContent.includes('Lab 6 report'));
    const study = cards().find(card => card.textContent.includes('Study session'));
    check(button(lab, 'Add to calendar')?.classList.contains('primary'), 'Lab 6 does not offer Add to calendar first');
    check(button(lab, 'Make a task'), 'Make a task is gone');
    check(button(study, 'Move the event')?.classList.contains('primary'), 'The moved study session does not offer Move');
    check(/You already have “Study session”/.test(study.textContent), 'The card does not say which event it moves');
    check(events().length === 4, 'Something was added before a click');

    button(lab, 'Add to calendar').click();
    await waitFor(() => /Added to School/.test(cards().find(c => c.textContent.includes('Lab 6 report')).textContent),
      'The card does not say it was added to the calendar');
    await waitFor(() => events().length === 5 && events().some(row => row.textContent.includes('Lab 6 report') &&
      !row.textContent.includes('Canvas')), 'The new event is not in Coming up');
    check(!document.querySelectorAll('#plannerTasks li[data-id]').length, 'Add to calendar made a task');

    button(cards().find(c => c.textContent.includes('Study session')), 'Move the event').click();
    await waitFor(() => /Moved in School/.test(cards().find(c => c.textContent.includes('Study session')).textContent),
      'The card does not say the event was moved');
    await waitFor(() => {
      const moved = events().find(row => row.textContent.includes('Study session'));
      let day = moved?.previousElementSibling;
      while (day && !day.classList.contains('day')) day = day.previousElementSibling;
      return moved && /7:00/.test(moved.textContent) && /Dec 15/.test(day?.textContent || '');
    }, 'Coming up does not show the study session on Tue, Dec 15 at 7:00 PM');
    check(events().length === 5, 'Moving added a second event');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL ' + error.message;
  }
})();
