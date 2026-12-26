// The Progress page and the Dashboard's Learning Progress card (user, 2026-12-25), from the approved mockup
// (docs/private/mockups/mockup-progress.html).
// Inject as /test.js on the scratch server (docs/private/tools/run_shared_history_page.py), whose notes, model and
// saved quizzes are made up. /test-seed adds finished tries from the past. Run at 1360x860 and 690x510.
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
  const button = (box, label) => [...$(box).querySelectorAll('button')].find(node => shown(node) && node.textContent.trim() === label);
  const row = (box, label) => [...$(box).querySelectorAll('li, tbody tr')].find(node => node.textContent.includes(label));

  try {
    // Progress is under Quiz in the sidebar. An unfinished quiz isn't progress, so both places say what to do.
    const nav = $('navProgress');
    check(nav && nav.previousElementSibling === $('navQuiz'), 'Progress does not follow Quiz in Study');
    await statusReady;
    const tops = [...document.querySelectorAll('nav[aria-label="Pages"] .nav')].filter(shown).map(node => node.getBoundingClientRect());
    // The smallest window is 690 wide with its frame, so the page itself gets about 666: one row has to fit in that.
    check(innerWidth > 720 || new Set(tops.map(box => box.top)).size === 1 && tops.at(-1).right <= 654, 'The sidebar buttons do not fit in one row');
    $('navDashboard').click();
    await waitFor(() => /No finished quizzes yet/.test(text('homeProgress')), 'The Dashboard card has no empty state');
    button('homeProgress', 'Make a quiz').click();
    check($('shell').dataset.page === 'quizPage', 'Make a quiz did not open Quiz');
    nav.click();
    check($('shell').dataset.page === 'progressPage' && nav.getAttribute('aria-current') === 'page', 'Progress did not open');
    await waitFor(() => shown($('progressEmpty')), 'No empty state');
    check(!shown($('progressBody')), 'Empty panels are shown with nothing in them');
    button('progressEmpty', 'Make a quiz').click();
    check($('shell').dataset.page === 'quizPage' && shown($('quizForm')), 'Make a quiz did not open New quiz');

    // Finished tries: every try counts in the totals, and courses and files use the latest answer to each question.
    const token = document.querySelector('meta[name=study-token]').content;
    await fetch('/test-seed', {method: 'POST', headers: {'X-Study-Token': token, 'Content-Type': 'application/json'}, body: '{}'});
    $('navDashboard').click();
    await waitFor(() => /40%/.test(text('homeProgress')) && /75%/.test(row('homeProgress', 'Biology')?.textContent), 'The Dashboard card did not update');
    button('homeProgress', 'Open Progress').click();
    await waitFor(() => shown($('progressBody')), 'Progress did not open from the Dashboard');
    check(/^3/.test(text('progressQuizzes')) && /^10/.test(text('progressQuestions')) && /^40%/.test(text('progressPercent')), 'The totals are wrong');
    check(/3 of 4/.test(row('progressCourses', 'Biology').textContent) && /0 of 2/.test(row('progressCourses', 'Statistics').textContent), 'By course is wrong');
    const files = [...$('progressFiles').querySelectorAll('li')];
    check(files.length === 2 && /gone\.md/.test(files[0].textContent) && /missed 1 of 2/.test(files[1].textContent), 'The missed notes are wrong');
    const tries = [...$('progressTries').querySelectorAll('tbody tr')];
    check(tries.length === 3 && /75%/.test(tries[0].textContent) && /25%/.test(tries[2].textContent), 'The tries are not listed newest first');
    check(document.scrollingElement.scrollWidth <= innerWidth && $('progressScroll').scrollWidth <= $('progressScroll').clientWidth,
      'The page is wider than the window');

    // The chart: a dot for each try, readable by pointing, with the keyboard, and by a screen reader.
    const dots = () => [...$('progressPlot').querySelectorAll('.hit')];
    check(dots().length === 3 && /Seeded cells.*25%/.test(dots()[0].getAttribute('aria-label')), 'The chart is wrong');
    dots()[2].dispatchEvent(new MouseEvent('mouseenter'));
    const tip = $('progressPlot').querySelector('.prog-tip');
    check(shown(tip) && /75%/.test(tip.textContent) && /3 of 4/.test(tip.textContent) && /Seeded cells/.test(tip.textContent), 'No tooltip');
    const edge = tip.getBoundingClientRect(), plot = $('progressPlot').getBoundingClientRect();
    check(edge.left >= plot.left - 1 && edge.right <= plot.right + 1, 'The tooltip leaves the chart');
    dots()[2].dispatchEvent(new MouseEvent('mouseleave'));
    check(!shown(tip), 'The tooltip stays');

    // Filters.
    document.querySelector('#progressPage input[name=progressDays][value="90"]').click();
    await waitFor(() => /^1/.test(text('progressQuizzes')) && /^75%/.test(text('progressPercent')), 'The time range did not apply');
    check(dots().length === 1, 'The chart ignores the time range');
    $('progressCourse').value = 'Statistics';
    $('progressCourse').dispatchEvent(new Event('change', {bubbles: true}));
    await waitFor(() => /^0/.test(text('progressQuizzes')) && /No finished quizzes/.test(text('progressPlot')), 'An empty range has no message');
    check(shown($('progressCourse')) && !shown($('progressEmpty')), 'The filters disappeared with nothing to show');
    document.querySelector('#progressPage input[name=progressDays][value=""]').click();
    await waitFor(() => /^0%/.test(text('progressPercent')), 'The course filter did not apply');

    // Notes that are gone say so; others open Quiz with the course and that file already chosen.
    button('progressFiles', 'Quiz me on this').click();
    check($('shell').dataset.page === 'quizPage', 'Quiz me on this did not open Quiz');
    await waitFor(() => /gone\.md/.test(text('quizStatus')) && $('quizStatus').classList.contains('error'), 'No message for notes that are gone');
    nav.click();
    $('progressCourse').value = 'Biology';
    $('progressCourse').dispatchEvent(new Event('change', {bubbles: true}));
    await waitFor(() => row('progressFiles', 'unselected.md') && !row('progressFiles', 'gone.md'), 'The missed notes ignore the course');
    button('progressFiles', 'Quiz me on this').click();
    await waitFor(() => $('quizFileList').querySelector('input:checked'), 'The file is not chosen');
    const ticked = [...$('quizFileList').querySelectorAll('input:checked')];
    check(ticked.length === 1 && ticked[0].value === 'Biology/unselected.md' && $('quizCourse').value === 'course:Biology' &&
      text('quizStatus') === '', 'The wrong file is chosen');

    // Review opens that try, not the latest one.
    nav.click();
    await waitFor(() => row('progressTries', '25%'), 'The first try is not listed');
    row('progressTries', '25%').querySelector('button').click();
    await waitFor(() => shown($('quizResult')) && /25%/.test(text('quizResult')), 'Review did not open the try');
    check(/Try 1 of 2/.test(text('quizResult')) && $('quizReview').querySelectorAll('.quiz-miss').length === 3, 'Review shows another try');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
