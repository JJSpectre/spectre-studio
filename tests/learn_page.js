// The Learn page (user, 2026-12-25), from the approved mockup (docs/private/mockups/mockup-learn.html).
// Inject as /test.js on the scratch server (docs/private/tools/run_shared_history_page.py), whose notes and model are
// made up. Run at 1360x860 and 690x510.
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
      check(performance.now() < deadline, message + ' · ' + document.querySelector('.main:not(.away)')?.innerText.slice(0, 400));
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const $ = id => document.getElementById(id);
  const shown = node => Boolean(node && node.checkVisibility({visibilityProperty: true}));
  const text = id => $(id).textContent;
  const button = label => [...document.querySelectorAll('#learnPage button')].find(node => shown(node) && node.textContent.trim() === label);
  async function press(label) {
    await waitFor(() => button(label) && !button(label).disabled, 'No button to press: ' + label);
    button(label).click();
  }
  const listed = title => [...document.querySelectorAll('#learnPast li')].find(row => row.textContent.includes(title));
  const steps = () => [...$('learnSteps').querySelectorAll('button')];
  const ready = () => steps().filter(node => !node.disabled).length;
  const pick = size => document.querySelector(`#learnForm input[name=learnSize][value="${size}"]`).click();
  function choose(select, value) {
    select.value = value;
    select.dispatchEvent(new Event('change', {bubbles: true}));
  }

  try {
    // Learn is between Libraries and Quiz, and every button still fits one row in the smallest window.
    const nav = $('navLearn');
    check(nav && nav.previousElementSibling === $('navLibraries') && nav.nextElementSibling === $('navQuiz'), 'Learn is not between Libraries and Quiz');
    await statusReady;
    const tops = [...document.querySelectorAll('.nav:not(#navSettings)')].filter(shown).map(node => node.getBoundingClientRect());
    check(innerWidth > 720 || new Set(tops.map(box => box.top)).size === 1 && tops.at(-1).right <= 654, 'The sidebar buttons do not fit in one row');
    nav.click();
    check($('shell').dataset.page === 'learnPage' && nav.getAttribute('aria-current') === 'page', 'Learn did not open');
    await waitFor(() => /No lessons yet/.test(text('learnPastStatus')), 'No empty state');

    // A topic is needed; Enter in it starts the lesson.
    choose($('learnLibrary'), 'all');
    choose($('learnCourse'), 'course:Biology');
    check($('learnMake').disabled, 'A lesson can start without a topic');
    const topic = value => { $('learnTopic').value = value; $('learnTopic').dispatchEvent(new Event('input', {bubbles: true})); };
    pick(3);
    topic('nothing to teach');
    $('learnTopic').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await waitFor(() => /Writing step 1/.test(text('learnStatus')) && $('learnTopic').disabled, 'No sign that step 1 is being written');
    await waitFor(() => /Nothing was saved/.test(text('learnStatus')), 'No message when nothing usable was written', 25);
    check($('learnTopic').value === 'nothing to teach' && !$('learnMake').disabled, 'The form did not come back after an error');
    topic('Cells');
    $('learnMake').click();

    // Step 1 can be read while step 2 is written.
    await waitFor(() => shown($('learnStep')), 'The lesson did not open', 25);
    check(/Cells/.test(text('learnAbout')) && /Biology/.test(text('learnChips')) && /3 steps/.test(text('learnChips')), 'The heading does not say which lesson this is');
    check(/Title 1/.test($('learnStep').querySelector('h2').textContent) && /Made-up paragraph/.test(text('learnStep')) && $('learnStep').querySelector('.katex'),
      'Step 1 is not shown, or its math is raw');
    check($('learnStep').querySelectorAll('.learn-flow li').length === 3, 'The diagram is missing');
    check(/Key idea/i.test(text('learnCards')) && /Example/i.test(text('learnCards')) && /Watch out/i.test(text('learnCards')), 'The cards are missing');
    check(/A cell uses energy/.test(text('learnSources')) && /\.md/.test(text('learnSources')), 'The notes behind the step are missing');
    await waitFor(() => /Being written/.test(text('learnSteps')) || ready() > 1, 'Step 2 is not being written by itself');
    const whole = document.scrollingElement;
    check(whole.clientWidth === innerWidth && whole.clientHeight === innerHeight && whole.scrollHeight <= innerHeight,
      'The window itself scrolls: ' + [...$('learnPage').querySelectorAll('*')].filter(node => getComputedStyle(node).position === 'absolute' &&
        !$('learnScroll').contains(node.offsetParent)).map(node => `${node.className} ${Math.round(node.getBoundingClientRect().right)}`).join(', '));
    check(whole.scrollWidth <= innerWidth && $('learnScroll').scrollWidth <= $('learnScroll').clientWidth, 'The page is wider than the window');
    if (innerWidth <= 1000) check(shown($('learnPick')) && !shown($('learnSteps')), 'The small window does not use the list of steps as a menu');
    else check(shown($('learnSteps')) && !shown($('learnPick')), 'The steps are not beside the lesson');

    // A number leads to its note.
    $('learnStep').querySelector('.ref').click();
    check($('learnSources').contains(document.activeElement), 'The number does not lead to its note');

    // Reading on before a step is ready waits for it, then shows it.
    await press('Next step');
    await waitFor(() => /Title 2/.test(text('learnStep')) && shown($('learnStep')), 'Step 2 did not open when it was ready', 25);
    check(steps()[0].classList.contains('read') && /1 of 3 read/.test(text('learnRead')), 'Step 1 is not marked as read');

    // A page that needs the model gets it: writing waits, then goes on when Learn is opened again.
    await press('Ask about this in Chat');
    await waitFor(() => $('shell').dataset.page === 'chatPage', 'Chat did not open once the step was written', 25);
    check(/Title 2/.test($('question').value) && $('scope').value === 'course:Biology', 'Chat did not open with the step');
    check(!$('thread').querySelector('.turn'), 'Chat sent the question by itself');
    $('question').value = '';
    nav.click();
    check(shown($('learnStep')) && /Title 2/.test(text('learnStep')), 'Coming back lost the step');
    await waitFor(() => ready() === 3, 'The last step was not written', 25);

    // It's saved: the list offers Continue at the first step not read.
    await press('Your lessons');
    await waitFor(() => listed('Cells') && /1 \/ 3/.test(listed('Cells').textContent), 'The lesson is not listed');
    listed('Cells').querySelector('button').click();
    await waitFor(() => shown($('learnStep')) && /Title 2/.test(text('learnStep')), 'Continue did not open the first unread step');
    if (innerWidth <= 1000) choose($('learnPick').querySelector('select'), '2');
    else steps()[2].click();
    await waitFor(() => /Title 3/.test(text('learnStep')), 'Choosing a step did not open it');
    await press('Previous');
    await press('Next step');
    await press('Finish lesson');
    await waitFor(() => shown($('learnDone')) && /3 of 3 read/.test(text('learnRead')), 'The lesson did not finish');

    // The end leads to a quiz on the same topic and notes.
    await press('Quiz me on this');
    check($('shell').dataset.page === 'quizPage', 'Quiz did not open');
    await waitFor(() => $('quizTopic').value === 'Cells' && $('quizCourse').value === 'course:Biology', 'Quiz is not set up for this lesson');

    // Stopping, a step that fails, and going on.
    nav.click();
    await press('New lesson');
    await waitFor(() => shown($('learnForm')) && /Read/.test(listed('Cells').textContent), 'New lesson did not open the form');
    pick(5);
    topic('Break step 2');
    $('learnMake').click();
    await waitFor(() => shown($('learnStep')), 'The second lesson did not open', 25);
    await waitFor(() => /step 2/.test(text('learnRunStatus')) && $('learnRunStatus').classList.contains('error'), 'A failed step says nothing', 25);
    check(shown($('learnStep')), 'A failed step hid the one being read');
    await press('Keep writing');
    await waitFor(() => ready() === 2 && button('Stop writing'), 'Writing did not go on', 25);
    await press('Stop writing');
    check(/after this step/.test(text('learnRunStatus')), 'Stop does not say when it stops');
    await waitFor(() => button('Keep writing') && !button('Keep writing').disabled && ready() === 3, 'Writing did not stop after the step', 25);
    await new Promise(resolve => setTimeout(resolve, 1800));
    check(ready() === 3 && button('Keep writing'), 'Writing went on after Stop writing');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
