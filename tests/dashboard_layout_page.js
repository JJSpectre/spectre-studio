// Dashboard: Learning Progress sits under "This library's index" in the right column on wide windows
// (user, 2026-12-14). Run with the scratch server (docs/private/tools/run_page_test.py) at 1360x860 and 690x510.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }

  try {
    const panels = [...document.querySelectorAll('#dashboardPage .d4-panels .panel')];
    const named = text => panels.find(panel => panel.querySelector('h2').textContent.startsWith(text));
    const index = named('This library'), progress = named('Learning Progress'), recent = named('Recent Activity');
    check(index && progress && recent, 'Dashboard panels are missing');
    check(index.parentElement === progress.parentElement, 'Learning Progress is not in the index column');
    check(index.nextElementSibling === progress, 'Learning Progress does not follow the index panel');
    const a = index.getBoundingClientRect(), b = progress.getBoundingClientRect(), r = recent.getBoundingClientRect();
    if (innerWidth >= 1120) {
      check(Math.abs(a.left - b.left) < 1 && Math.abs(a.width - b.width) < 1, 'Learning Progress is not in the right column');
      check(b.top >= a.bottom, 'Learning Progress is not under the index panel');
      check(b.left > r.right, 'Learning Progress is still under Recent Activity');
    } else {
      check(b.top >= a.bottom, 'Learning Progress is not after the index panel');
    }
    check(document.documentElement.scrollWidth <= innerWidth, 'The page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
