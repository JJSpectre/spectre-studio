// Run in the real page with the scratch server and its fake model.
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

  function type(field, value) {
    field.value = value;
    field.dispatchEvent(new Event('input', {bubbles: true}));
  }

  try {
    const nav = document.getElementById('navGeneral');
    check(nav, 'General is missing from the sidebar');
    nav.click();
    const page = document.getElementById('generalPage');
    check(page && nav.getAttribute('aria-current') === 'page', 'General did not open');

    const question = page.querySelector('#generalQuestion');
    const send = question.form.querySelector('button[type="submit"]');
    const thread = page.querySelector('#generalThread');
    const fresh = page.querySelector('#generalFresh');
    const earlier = 'An archived question about Saturday';
    const later = 'A new question about Sunday';

    async function ask(prompt, count) {
      type(question, prompt);
      await waitFor(() => !send.disabled, 'General Send did not become available');
      send.click();
      await waitFor(() => question.value === '' &&
        thread.querySelectorAll('.turn .answer:not(.error)').length === count,
      'General did not finish an answer');
      const turn = thread.querySelectorAll('.turn')[count - 1];
      check(turn.querySelector('.bubble').textContent.includes(prompt), 'The wrong question appeared');
      check(turn.querySelector('.answer').textContent.trim(), 'The answer is empty');
      return turn;
    }

    const archivedTurn = await ask(earlier, 1);
    type(question, later);
    fresh.click();
    await waitFor(() => thread.querySelector('.general-fresh-marker'),
                  'Start fresh did not add a boundary to the thread');
    check(question.value === later, 'Start fresh cleared the draft');
    check(thread.contains(archivedTurn), 'Start fresh removed the earlier turn');
    await ask(later, 2);

    const history = page.querySelector('#generalHistory');
    if (history.hidden) page.querySelector('#generalSearchToggle').click();
    const search = history.querySelector('input[type="search"]');
    type(search, 'saturday');
    const matches = history.querySelector('#generalSearchResults');
    await waitFor(() => matches.querySelector('button'), 'Search could not find the earlier turn');
    check(matches.querySelectorAll('button').length === 1, 'Search returned unrelated turns');
    const match = matches.querySelector('button');
    check(/earlier/i.test(match.textContent), 'Search did not label the earlier result');
    match.click();
    check(archivedTurn.contains(document.activeElement), 'Search did not focus the original turn');
    check(page.scrollWidth <= page.clientWidth + 1, 'General has horizontal overflow');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
