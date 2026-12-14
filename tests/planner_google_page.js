// Planner step 6 (user, 2026-12-14): Google Calendar in Coming up, read-only, from its secret iCal address. Run on
// the scratch server (docs/private/tools/run_page_test.py) at 1360x860 and 690x510; its fake Google serves made-up
// events on 127.0.0.1:18765, and its vault is a fake, so no real calendar is reached.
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
  const events = () => [...$('plannerAgenda').querySelectorAll('li.ev')];
  const secret = 'http://127.0.0.1:18765/calendar/ical/someone%40gmail.example/private-0123456789abcdef0123456789abcdef/basic.ics';

  try {
    $('navPlanner').click();
    await waitFor(() => /Google Calendar/.test($('plannerAgendaStatus').textContent), 'Coming up does not mention Google Calendar');
    check(shown($('plannerGoogleAdd')) && !shown($('plannerGoogleForm')), 'Add Google Calendar is not offered');

    $('plannerGoogleAdd').click();
    check(shown($('plannerGoogleForm')), 'The Google Calendar box did not open');
    check(/Secret address in iCal format/.test($('plannerGoogleForm').textContent), 'It does not say which address to paste');
    check($('plannerGoogleUrl').type === 'password', 'The secret address is shown on screen');

    // A public address is refused with a message; nothing is added.
    type($('plannerGoogleUrl'), 'https://calendar.google.com/calendar/ical/x%40gmail.com/public/basic.ics');
    enter($('plannerGoogleUrl'));
    await waitFor(() => /Secret address in iCal format/.test($('plannerAgendaStatus').textContent), 'A wrong address got no message');
    check(!shown($('plannerGoogleRow')), 'Google shows as added after a refused address');

    // The secret address: Google's events join Coming up, repeats included, named by their calendar.
    type($('plannerGoogleUrl'), secret);
    enter($('plannerGoogleUrl'));
    await waitFor(() => events().some(row => row.textContent.includes('Computer Science lecture')), 'Google events are not listed');
    check(shown($('plannerGoogleRow')) && !shown($('plannerGoogleForm')) && !shown($('plannerGoogleAdd')), 'Google does not show as added');
    check($('plannerGoogleUrl').value === '', 'The secret address stayed in the box');
    check(!$('plannerGoogleRow').textContent.includes('private-'), 'The secret address is shown on the page');
    const lecture = events().find(row => row.textContent.includes('Computer Science lecture'));
    check(lecture.textContent.includes('Personal'), 'The event does not name its calendar');
    check(!document.body.textContent.includes('email the user'), 'Event descriptions are shown');

    // Remove: the events leave Coming up.
    $('plannerGoogleRemove').click();
    await waitFor(() => !events().length && shown($('plannerGoogleAdd')), 'Removing Google Calendar left its events');

    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
