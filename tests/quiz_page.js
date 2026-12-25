// The Quiz page (user, 2026-12-25), from the approved mockup (docs/private/mockups/mockup-quiz.html).
// Inject as /test.js on the scratch server (docs/private/tools/run_shared_history_page.py), whose notes, model and
// saved quizzes are made up. Run at 1360x860 and 690x510.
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
      check(performance.now() < deadline, message + ' · ' + document.getElementById('quizPage')?.innerText.slice(0, 300));
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const $ = id => document.getElementById(id);
  const shown = node => Boolean(node && node.checkVisibility({visibilityProperty: true}));
  const buttons = () => [...document.querySelectorAll('#quizPage button')].filter(shown);
  const button = text => buttons().find(node => node.textContent.trim() === text);
  async function press(text) {
    await waitFor(() => button(text) && !button(text).disabled, 'No button to press: ' + text);
    button(text).click();
  }
  const choices = () => [...document.querySelectorAll('#quizChoices label')];
  const choice = start => choices().find(node => node.querySelector('.quiz-text').textContent.startsWith(start));
  const number = () => $('quizNumber').textContent;
  const listed = title => [...document.querySelectorAll('#quizPast li')].find(row => row.textContent.includes(title));
  const pick = (name, value) => document.querySelector(`#quizForm input[name=${name}][value="${value}"]`).click();
  function choose(select, value) {
    select.value = value;
    select.dispatchEvent(new Event('change', {bubbles: true}));
  }
  const rightText = 'Right';

  try {
    // The Quiz is in the sidebar, under Libraries, and opens on New quiz with the saved quizzes beside it.
    const nav = $('navQuiz');
    check(nav && nav.previousElementSibling === $('navLibraries'), 'Quiz is not in the sidebar under Libraries');
    await statusReady;
    nav.click();
    check($('shell').dataset.page === 'quizPage' && nav.getAttribute('aria-current') === 'page', 'Quiz did not open');
    await waitFor(() => shown($('quizForm')) && listed('Week 9'), 'The saved quiz is not listed');
    check(/not finished/.test(listed('Week 9').textContent) && listed('Week 9').querySelector('button').textContent === 'Continue',
      'An unfinished quiz does not offer Continue');

    // Choosing notes: a course can be narrowed to files, and none ticked is not "all of them".
    choose($('quizLibrary'), 'all');
    check($('quizFiles').disabled, 'Files can be chosen without a course');
    choose($('quizCourse'), 'course:Biology');
    check(!$('quizFiles').disabled, 'Files cannot be chosen within a course');
    choose($('quizFiles'), 'choose');
    await waitFor(() => document.querySelectorAll('#quizFileList input').length >= 2, 'The course files are not listed');
    $('quizMake').click();
    await waitFor(() => /Tick at least one file/.test($('quizStatus').textContent), 'No message for no ticked files');
    choose($('quizFiles'), 'all');
    check(!shown($('quizFileList')), 'The file list stays open for all files');

    // Making a quiz: Enter in Topic starts it, the controls wait, and progress is shown.
    pick('quizSize', 5);
    $('quizTopic').value = 'nothing to ask';
    $('quizTopic').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await waitFor(() => $('quizMake').disabled && $('quizTopic').disabled, 'The form is not disabled while writing');
    await waitFor(() => /Nothing was saved/.test($('quizStatus').textContent), 'No message when no question was usable', 25);
    check($('quizStatus').classList.contains('error') && !$('quizMake').disabled, 'The form did not come back after an error');
    check($('quizTopic').value === 'nothing to ask', 'The topic was lost');
    $('quizTopic').value = 'Cells';
    $('quizMake').click();
    await waitFor(() => /Writing questions/.test($('quizStatus').textContent), 'No progress while writing');
    await waitFor(() => shown($('quizQuestion')), 'The quiz did not start', 25);
    check(/Cells/.test($('quizAbout').textContent) && /5/.test($('quizChips').textContent) && /Medium/.test($('quizChips').textContent),
      'The heading does not say which quiz this is');
    check(number() === '1' && choices().length === 4 && !shown($('quizWhy')), 'Question 1 is not shown as it should be');
    check(button('Previous').disabled && button('Check answer').disabled, 'Previous or Check answer works too early');

    // The question and its buttons stay together, on screen without scrolling.
    const box = button('Check answer').getBoundingClientRect();
    check(box.bottom <= innerHeight && box.right <= innerWidth, 'Check answer is off the screen');
    check(document.scrollingElement.scrollWidth <= innerWidth, 'The page is wider than the window');

    // A wrong answer: both answers are named in words, then the reason and the note it came from.
    choice('Wrong').click();
    check(!button('Check answer').disabled, 'Check answer stays disabled');
    choice('Wrong').querySelector('input').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await waitFor(() => shown($('quizWhy')), 'Enter did not check the answer');
    const wrong = choices().find(node => node.classList.contains('wrong'));
    check(/Your answer/.test(wrong.textContent) && /Correct answer/.test(choice(rightText).textContent), 'The answers are not named');
    check(choices().every(node => node.querySelector('input').disabled), 'A checked answer can still change');
    check(/Explanation/.test($('quizWhy').textContent) && $('quizWhy').querySelector('.katex'), 'No explanation, or its math is raw');
    check(/\.md/.test($('quizWhy').querySelector('.quiz-cite').textContent) &&
      /A cell/.test($('quizWhy').querySelector('.quiz-cite').textContent), 'No cited passage');
    check(!button('Open page 4'), 'A note without pages offers a page');
    check(/0 \/ 1/.test($('quizScore').textContent) && $('quizBest').textContent === 'None yet', 'The score so far is wrong');
    check(document.activeElement === button('Next question'), 'Next question is not focused');

    // "This question is wrong" leaves it out of the score, and can be taken back.
    await press('This question is wrong');
    await waitFor(() => button('Count this question again') && /0 \/ 0/.test($('quizScore').textContent), 'It still counts');
    await press('Count this question again');
    await waitFor(() => button('This question is wrong') && /0 \/ 1/.test($('quizScore').textContent), 'It does not count again');

    // Ask about this in Chat fills in the question for this course and sends nothing.
    await press('Ask about this in Chat');
    check($('shell').dataset.page === 'chatPage' && /Made-up question/.test($('question').value) && $('scope').value === 'course:Biology',
      'Chat did not open with the question');
    check(!$('thread').querySelector('.turn'), 'Chat sent the question by itself');
    $('question').value = '';
    nav.click();
    check(shown($('quizQuestion')) && number() === '1', 'Coming back lost the question');

    // Skip leaves a question for later; Previous looks back at a checked one.
    await press('Next question');
    check(number() === '2', 'Next question did not open question 2');
    await press('Skip');
    check(number() === '3', 'Skip did not open question 3');
    for (const at of ['3', '4', '5']) {
      check(number() === at, 'Expected question ' + at + ', not ' + number());
      choice(rightText).click();
      await press('Check answer');
      await waitFor(() => shown($('quizWhy')), 'Question ' + at + ' was not checked');
      if (at === '4') {
        await press('Previous');
        check(number() === '3' && shown($('quizWhy')), 'Previous does not show the checked question');
        await press('Next question');
        check(number() === '5', 'Next question went to ' + number());
      } else await press('Next question');
    }
    check(number() === '2', 'The skipped question did not come back');

    // It's saved as it goes: the list offers Continue, at the same place.
    await press('Your quizzes');
    await waitFor(() => listed('Cells') && /4 \/ 5/.test(listed('Cells').textContent), 'The unfinished quiz is not listed');
    listed('Cells').querySelector('button').click();
    await waitFor(() => shown($('quizQuestion')) && number() === '2', 'Continue did not open the unanswered question');
    choice(rightText).click();
    await press('Check answer');
    await press('See results');
    await waitFor(() => shown($('quizResult')), 'No results');
    check(/80%/.test($('quizResult').textContent) && /4 of 5 correct/.test($('quizResult').textContent), 'The result is wrong');
    check($('quizBest').textContent === '80%' && !button('Finish early'), 'The best score or Finish early is wrong');
    check(!button('Your quizzes').disabled, 'Your quizzes stays disabled on the results');
    const missed = [...document.querySelectorAll('#quizReview .quiz-miss')];
    check(missed.length === 1 && /Wrong/.test(missed[0].textContent) && /Right answer/.test(missed[0].textContent) &&
      /\.md/.test(missed[0].textContent), 'The missed question is not reviewed');

    // Practice asks the missed one again plus a new one from the same page.
    await press('Practice the one you missed');
    await waitFor(() => shown($('quizQuestion')) && /Practice: Cells/.test($('quizAbout').textContent), 'Practice did not start', 25);
    check(document.querySelectorAll('#quizList li').length === 2, 'Practice should have the missed question and a new one');

    // At the end, like a test: nothing is given away until it's finished, and an answer can change.
    await press('Your quizzes');
    await waitFor(() => shown($('quizForm')), 'New quiz did not open');
    pick('quizReveal', 'end');
    $('quizMake').click();
    await waitFor(() => shown($('quizQuestion')) && !$('quizMake').disabled, 'The test did not start', 25);
    check(!button('Check answer') && !/\d/.test($('quizScore').textContent), 'A test shows a check or a score');
    choice('Wrong').click();
    await press('Next question');
    await waitFor(() => number() === '2', 'The test did not go on');
    check(!document.querySelector('#quizList .ok, #quizList .no') && !shown($('quizWhy')), 'A test gives an answer away');
    await press('Previous');
    check(choices().some(node => node.querySelector('input').checked), 'The saved answer is not shown');
    choice(rightText).click();
    await press('Next question');
    await waitFor(() => number() === '2', 'The changed answer was not saved');
    await press('Finish early');
    await waitFor(() => shown($('quizResult')) && /20%/.test($('quizResult').textContent), 'The test result is wrong');
    check(document.querySelectorAll('#quizReview .quiz-miss').length === 4 && /Not answered/.test($('quizReview').textContent) &&
      /Explanation/.test($('quizReview').textContent), 'The test does not explain what was missed');
    await press('Retake');
    await waitFor(() => shown($('quizQuestion')) && number() === '1' && !document.querySelector('#quizChoices input:checked'),
      'Retake did not start over');

    // A cited PDF page opens in its window.
    await press('Your quizzes');
    await waitFor(() => listed('Week 9'), 'The saved quizzes are gone');
    listed('Week 9').querySelector('button').click();
    await waitFor(() => /What does the page say/.test($('quizQuestion').textContent), 'The PDF quiz did not open');
    choice('Two').click();
    await press('Check answer');
    await press('Open page 4');
    const token = document.querySelector('meta[name=study-token]').content;
    let opened = 0;
    for (let tries = 0; tries < 80 && !opened; tries++) {
      opened = (await (await fetch('/test-pages', {method: 'POST', headers: {'X-Study-Token': token, 'Content-Type': 'application/json'},
        body: '{}'})).json()).opened;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    check(opened === 1, 'The cited page did not open');
    await press('See results');
    await waitFor(() => /100%/.test($('quizResult').textContent) && /every question/.test($('quizReview').textContent), 'A perfect score is not shown');
    await press('New quiz');
    await waitFor(() => shown($('quizForm')), 'New quiz did not open the form');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
