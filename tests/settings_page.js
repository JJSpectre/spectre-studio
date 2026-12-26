// The Settings page (user, 2026-12-25), from the approved mockup (docs/private/mockups/mockup-settings.html).
// Inject as /test.js on the scratch server (docs/private/tools/run_shared_history_page.py), whose notes, lessons and
// quizzes are made up. Run at 1360x860 and 690x510.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  async function waitFor(predicate, message, seconds = 15) {
    const deadline = performance.now() + seconds * 1000;
    while (!predicate()) {
      check(performance.now() < deadline, message + ' · ' + document.querySelector('.main:not(.away)')?.innerText.slice(0, 300));
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const $ = id => document.getElementById(id);
  const shown = node => Boolean(node && node.checkVisibility({visibilityProperty: true}));
  const post = async (path, data = {}) => {
    const token = document.querySelector('meta[name="study-token"]').content;
    const response = await fetch('/api/' + path, {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Study-Token': token}, body: JSON.stringify(data)});
    return response.json();
  };
  const row = title => [...document.querySelectorAll('#settingsPage .set-rows li')].find(item => item.querySelector('b')?.textContent === title);
  const press = (title, label) => {
    const button = [...row(title).querySelectorAll('button')].find(node => node.textContent.trim() === label);
    check(shown(button) && !button.disabled, `${title} has no ${label} button to press`);
    button.click();
  };
  function choose(select, value) {
    select.value = value;
    select.dispatchEvent(new Event('change', {bubbles: true}));
  }
  const open = async section => {
    $('navSettings').click();
    if (innerWidth <= 1000) choose($('setPick'), section);
    else document.querySelector(`#setList [data-set="${section}"]`).click();
    check(shown(document.querySelector(`#settingsPage .set-main[data-set="${section}"]`)), section + ' did not open');
    check([...document.querySelectorAll('#settingsPage .set-main')].filter(shown).length === 1, 'More than one section shows');
  };
  const saved = async (key, value) => {
    let now;
    for (let tries = 0; tries < 80; tries++) {
      now = (await post('settings'))[key];
      if (now === value) return;
      await new Promise(resolve => setTimeout(resolve, 25));
    }
    check(false, `${key} was saved as ${now}, not ${value}`);
  };

  try {
    // Settings is in the separate app controls, including at the smallest width.
    await statusReady;
    const nav = $('navSettings');
    check(shown(nav) && shown($('dashboardPage')), 'Settings is missing, or the app did not open on the Dashboard');
    if (innerWidth <= 720) {
      const box = nav.getBoundingClientRect(), pages = document.querySelector('nav[aria-label="Pages"]').getBoundingClientRect();
      check(nav.parentElement === $('navEngine').parentElement && box.top >= pages.bottom && box.right <= innerWidth,
        'Settings does not fit in the app controls below the main pages');
    }
    nav.click();
    check($('shell').dataset.page === 'settingsPage' && nav.getAttribute('aria-current') === 'page', 'Settings did not open');

    // Text size and motion work at once, on every page, and are saved.
    await open('general');
    const wide = page => page.scrollWidth <= page.clientWidth + 1 && document.scrollingElement.scrollWidth <= innerWidth &&
      document.scrollingElement.scrollHeight <= innerHeight;
    const before = row('Text size').querySelector('b').getBoundingClientRect().height;
    document.querySelector('#settingsPage input[name=setText][value=large]').click();
    check(row('Text size').querySelector('b').getBoundingClientRect().height > before * 1.1, 'Large text is not larger');
    await saved('text', 'large');
    for (const link of document.querySelectorAll('button.nav, .section-nav [data-page], #navChats')) {
      link.click();
      await new Promise(resolve => setTimeout(resolve, 200));
      const page = document.querySelector('.main:not(.away)');
      check(wide(page), page.id + ' does not fit with large text');
    }
    await open('general');
    document.querySelector('#settingsPage input[name=setText][value=normal]').click();
    $('setCalm').click();
    check(document.documentElement.classList.contains('calm'), 'Less motion does nothing');
    await saved('calm', true);

    // Where to start. The courses are the ones in the index.
    choose($('setStart'), 'last');
    await saved('start', 'last');
    $('navQuiz').click();
    await saved('last_page', 'quizPage');
    await open('general');
    check([...$('setScope').options].some(item => item.value === 'course:Biology'), 'The courses are not offered');
    choose($('setScope'), 'course:Biology');
    await saved('scope', 'course:Biology');

    // Studying: the forms start with these.
    await open('study');
    for (const [name, value] of [['setLesson', 3], ['setQuiz', 20], ['setLevel', 'hard']]) document.querySelector(`#settingsPage input[name=${name}][value="${value}"]`).click();
    choose($('setReveal'), 'end');
    await saved('quiz_reveal', 'end');
    const picked = name => document.querySelector(`input[name=${name}]:checked`).value;
    check(picked('learnSize') === '3' && picked('quizSize') === '20' && picked('quizDifficulty') === 'hard' && picked('quizReveal') === 'end',
      'The forms do not start with the chosen values');

    // Web search moved here; tests/engine_web_search_page.js checks its buttons.
    await open('web');
    check(!$('enginePage').querySelector('#webAllowed') && shown($('webAllowed')), 'Web search is not on this page only');
    await waitFor(() => !/Checking/.test($('webState').textContent), 'SearXNG’s state is missing');

    // Accounts: Connect opens the Planner's own form for that account.
    await open('accounts');
    await waitFor(() => row('Gmail') && /Not connected/.test(row('Gmail').textContent), 'The accounts are missing');
    press('Gmail', 'Connect…');
    await waitFor(() => $('shell').dataset.page === 'plannerPage' && shown($('plannerConnect')) && $('plannerKind').value === 'gmail', 'The Gmail form did not open');
    await open('accounts');
    await waitFor(() => row('Google Calendar'), 'Google Calendar is missing');
    press('Google Calendar', 'Connect…');
    await waitFor(() => shown($('plannerGoogleForm')), 'The Google Calendar form did not open');

    // Your data: delete only what is ticked, after asking.
    check((await fetch('/test-seed-saved', {method: 'POST', body: '{}'})).ok, 'Could not make the example lessons and quizzes');
    for (const [title, name] of [['Lessons', 'lesson'], ['Quizzes and scores', 'quiz']]) {
      await open('data');
      await waitFor(() => new RegExp('2 ' + (name === 'quiz' ? 'quizzes' : 'lessons')).test(row(title).textContent) && /[KM]B/.test(row(title).textContent), title + ' are not counted');
      press(title, 'Choose and delete…');
      const dialog = $('savedDialog');
      await waitFor(() => dialog.open && dialog.querySelectorAll('input[type=checkbox]').length === 2, 'The list to delete from is missing');
      check($('savedDelete').disabled && /can’t be undone/.test(dialog.textContent), 'Nothing ticked can be deleted, or it does not warn');
      [...dialog.querySelectorAll('label')].find(node => /Genes/.test(node.textContent)).querySelector('input').click();
      check(/Delete 1 /.test($('savedDelete').textContent) && !$('savedDelete').disabled, 'The button does not say what it deletes');
      $('savedCancel').click();
      await waitFor(() => !dialog.open, 'Cancel did not close the dialog');
      press(title, 'Choose and delete…');
      await waitFor(() => dialog.open && dialog.querySelectorAll('input[type=checkbox]').length === 2, 'Cancel deleted something');
      [...dialog.querySelectorAll('label')].find(node => /Genes/.test(node.textContent)).querySelector('input').click();
      $('savedDelete').click();
      await waitFor(() => !dialog.open && new RegExp('1 ' + name + '(?![a-z])').test(row(title).textContent), 'The count did not change');
    }
    $('navQuiz').click();
    await waitFor(() => /Cells/.test($('quizPast').textContent) && !/Genes/.test($('quizPast').textContent), 'Quiz still lists the deleted one');
    await open('data');
    press('Memories', 'Manage…');
    await waitFor(() => $('generalMemoryDialog').open, 'Memory did not open');
    $('generalMemoryDone').click();
    check(row('Answer ratings').querySelectorAll('button').length === 2, 'Export and Clear are missing');
    press('Chats', 'Open Saved chats');
    check($('shell').dataset.page === 'chatsPage', 'Saved chats did not open');

    await open('about');
    await waitFor(() => /[0-9a-f]{7}|Unknown/.test(row('Version').textContent), 'The version is missing');
    press('Models', 'Open Engine');
    check($('shell').dataset.page === 'enginePage', 'Engine did not open');

    // The next start uses the choices.
    await saved('last_page', 'enginePage');
    const page = await (await fetch('/')).text(), kept = JSON.parse(page.split('id="savedSettings">')[1].split('</script>')[0]);
    check(kept.start === 'last' && kept.last_page === 'enginePage' && kept.quiz_size === 20, 'The next start would not use the choices');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
