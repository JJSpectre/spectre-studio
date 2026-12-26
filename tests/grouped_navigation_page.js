// Run on a scratch server with the shared-history fixture at 1360x860 and 690x510.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);
  const byId = id => document.getElementById(id);
  const visible = item => item?.checkVisibility({visibilityProperty: true});
  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  function open(id, page, group, tab = id) {
    check(visible(byId(id)), id + ' is not visible');
    byId(id).click();
    check(byId('shell').dataset.page === page && visible(byId(page)), page + ' did not open');
    check(byId(group).getAttribute('aria-current') === 'page', group + ' is not selected');
    check(byId(tab).getAttribute('aria-current') === 'page', tab + ' is not selected');
    check(document.documentElement.scrollWidth <= innerWidth, page + ' scrolls sideways');
  }

  try {
    await statusReady;
    const primary = [...document.querySelectorAll('nav[aria-label="Pages"] .nav')];
    check(primary.map(button => button.textContent.trim()).join(', ') === 'Dashboard, Chat, Study, Libraries, Planner',
      'Expected Dashboard, Chat, Study, Libraries, Planner in the primary navigation');
    const utilities = [...document.querySelectorAll('nav[aria-label="App controls"] .nav')];
    check(utilities.map(button => button.textContent.trim()).join(', ') === 'Engine, Settings', 'App controls are missing');
    check(byId('shell').dataset.page === 'dashboardPage', 'A fresh profile did not start on Dashboard');

    open('navStudy', 'learnPage', 'navStudy', 'navLearn');
    open('navQuiz', 'quizPage', 'navStudy');
    open('navProgress', 'progressPage', 'navStudy');
    open('navLearn', 'learnPage', 'navStudy');
    open('navLibraries', 'librariesPage', 'navLibraries', 'tabLibraries');
    open('navDocuments', 'documentsPage', 'navLibraries');
    open('tabLibraries', 'librariesPage', 'navLibraries');
    open('navChat', 'chatPage', 'navChat', 'tabChat');
    open('navCode', 'codePage', 'navChat');
    if (!visible(byId('chatHistory'))) byId('codeHistoryOpen').click();
    check(visible(byId('chatHistory')), 'History did not open from Code');
    open('navChats', 'chatsPage', 'navChat');
    open('navProjects', 'projectsPage', 'navChat');
    check(!visible(byId('chatHistory')), 'Shared history appeared inside a project');
    open('tabChat', 'chatPage', 'navChat');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
