// The combined Chat page, from the approved mockup: history beside Chat (behind History in a narrow window), the
// source and options under the question, new chats in Ask anything, and no General page. Run at 1360x860 and
// 690x510 with docs/private/tools/run_shared_history_page.py (synthetic histories and fake model).
(async () => {
  const output = document.createElement('output');
  output.id = 'page-test-result';
  document.body.append(output);
  const byId = id => document.getElementById(id);
  let stage = 'SETUP';
  const check = (condition, message) => { if (!condition) throw new Error(message); };
  async function waitFor(predicate, message) {
    const deadline = performance.now() + 8000;
    while (!predicate()) {
      check(performance.now() < deadline, message + ' · ' + byId('message').textContent);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const shown = node => Boolean(node && node.checkVisibility({visibilityProperty: true}));
  const turns = () => [...byId('thread').querySelectorAll('.turn')];
  function pick(id, value) {
    byId(id).value = value;
    byId(id).dispatchEvent(new Event('change', {bubbles: true}));
  }
  function type(text) {
    byId('question').value = text;
    byId('question').dispatchEvent(new Event('input', {bubbles: true}));
  }
  const wide = innerWidth > 720;
  const rows = () => [...document.querySelectorAll('#historyList .history-row')];
  const row = title => rows().find(open => open.textContent === title);
  const noOverflow = () => document.documentElement.scrollWidth <= innerWidth;
  const inside = node => { const box = node.getBoundingClientRect(); return box.width > 0 && box.left >= 0 && box.right <= innerWidth + 1 && box.top >= 0 && box.bottom <= innerHeight + 1; };
  async function history() {
    if (!wide && !shown(byId('chatHistory'))) byId('historyOpen').click();
    await waitFor(() => shown(byId('chatHistory')) && rows().length, 'Chat history did not show');
  }

  try {
    await statusReady;
    stage = 'NAVIGATION';
    check(!byId('navGeneral') && !byId('generalPage'), 'The General page is still there');
    check(shown(byId('dashboardPage')) && byId('navDashboard').getAttribute('aria-current') === 'page',
      'A fresh profile did not open with Dashboard selected');
    const firstPage = document.querySelector('nav[aria-label="Pages"] button');
    check(firstPage.id === 'navDashboard', 'Dashboard is not first in the sidebar: found ' + firstPage.textContent.trim());
    check(!shown(byId('chatHistory')), 'Chat history shows on the Dashboard');
    byId('navChat').click();

    stage = 'NEW CHAT';
    check(byId('source').value === 'general' && byId('deckTitle').textContent === 'Ask anything', 'A new chat does not start in Ask anything');
    check(shown(byId('source')) && !shown(byId('scope')) && !shown(byId('mode')), 'Library choices show in Ask anything');
    pick('source', 'notes');
    check(['source', 'library', 'scope', 'mode', 'thinkHarder'].every(id => shown(byId(id)) && inside(byId(id)) && byId('form').contains(byId(id))),
      'The library choices are not all under the question');
    check(byId('mode').value === 'explain' && byId('deckTitle').textContent === 'Ask your notes', 'Use my library is not Explain');
    pick('mode', 'solve');
    pick('source', 'general');
    pick('source', 'notes');
    check(byId('mode').value === 'solve', 'Solve was lost by switching sources');
    byId('question').dispatchEvent(new Event('input'));
    check(inside(byId('send')) && inside(byId('question')) && noOverflow(), 'The composer does not fit');

    stage = 'HISTORY';
    check(shown(byId('historyOpen')) === !wide, 'The History button is wrong for this width');
    await history();
    check(inside(byId('chatHistory')), 'Chat history is cut off');
    check(rows().length === 2 && rows().filter(open => open.textContent === 'General').length === 1, 'Chat history lists ' + rows().map(open => open.textContent));
    byId('historySearch').value = 'grounded';
    byId('historySearch').dispatchEvent(new Event('input', {bubbles: true}));
    check(rows().length === 1 && row('Synthetic grounded chat'), 'Search did not narrow the list');
    byId('historySearch').value = 'cells use';   // only in an answer
    byId('historySearch').dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => rows().length === 1, 'Search did not look inside messages');
    check(rows()[0].title === 'Synthetic grounded chat' && rows()[0].querySelector('small')?.textContent === 'Cells use energy [1].',
      'The matching message is not shown: ' + rows()[0].textContent);
    check(byId('historyList').scrollWidth <= byId('historyList').clientWidth, 'The excerpt makes the history scroll sideways');
    byId('historySearch').value = 'not in any chat';
    byId('historySearch').dispatchEvent(new Event('input', {bubbles: true}));
    await waitFor(() => byId('historyList').textContent === 'No chats match.', 'No result is not explained');
    byId('historySearch').value = '';
    byId('historySearch').dispatchEvent(new Event('input', {bubbles: true}));
    row('General').click();
    await waitFor(() => turns().length === 2 && byId('chatTitle').textContent.includes('General'), 'General did not open');
    check(wide || !shown(byId('chatHistory')), 'History stayed open over the chat');
    check(byId('source').value === 'general' && turns()[0].querySelector('.reply-label .data-chip').textContent === 'Ask anything', 'General is not marked Ask anything');
    check(!shown(byId('chatStrip')), 'The status strip takes space in a conversation');
    byId('chatOptions').click();
    check(shown(byId('chatRename')) && byId('chatRename').disabled, 'General can be renamed');
    byId('chatOptionsMenu').hidePopover();

    stage = 'NOTES CHAT';
    await history();
    check(row('General').getAttribute('aria-current') === 'true', 'The open chat is not marked');
    row('Synthetic grounded chat').click();
    await waitFor(() => turns().length === 1 && byId('chatTitle').textContent.includes('Synthetic'), 'The notes chat did not open');
    check(byId('source').value === 'notes' && byId('scope').value === 'course:Biology' && shown(byId('filesButton')), 'The library choice was not restored');
    check(turns()[0].querySelector('.reply-label .data-chip').textContent === 'Biology', 'The answer does not say what it searched');
    check(inside(byId('filesButton')) && inside(byId('send')) && noOverflow(), 'The composer does not fit with files');
    byId('chatOptions').click();
    byId('chatRename').click();
    check(byId('renameDialog').open && byId('renameInput').value === 'Synthetic grounded chat', 'Rename chat did not open');
    const long = 'A long chat title that cannot fit beside the chat without being shortened';
    byId('renameInput').value = long;
    byId('renameForm').requestSubmit();
    await waitFor(() => !byId('renameDialog').open && row(long), 'The new name is not in the history');
    await history();
    check(byId('historyList').scrollWidth <= byId('historyList').clientWidth, 'A long title makes the history scroll sideways');
    if (!wide) byId('chatHistory').hidePopover();
    byId('new').click();
    check(turns().length === 0 && byId('source').value === 'general', 'New chat did not start in Ask anything');
    output.textContent = 'PASS';
  } catch (error) {
    output.textContent = 'FAIL [' + stage + '] ' + error.message;
  }
})();
