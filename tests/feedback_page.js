// Learning from your ratings (user, 2026-12-14), from the approved mockup (docs/private/mockups/mockup-feedback.html).
// Inject as /test.js on a scratch server started with FAKE_MODELS=engine (made-up Big 27B loaded for Chat, Coder 14B).
// Run at 1360x860 and 690x510. A thumbs up or down under an answer saves it with the question, answer, model and
// role; clicking again takes it back; a thumbs down offers reasons. Code gets Think harder. The Engine page shows
// what was rated, offers "Move it to first?" (only a suggestion), exports JSONL and clears after asking.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  async function waitFor(predicate, message, seconds = 10) {
    const deadline = performance.now() + seconds * 1000;
    while (!predicate()) {
      check(performance.now() < deadline, message);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const $ = id => document.getElementById(id);
  const sent = [];
  let suggest = false;
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const request = new Request(input, init);
    const path = new URL(request.url).pathname;
    if (/^\/api\/(rate|ratings.*|code-ask|general-ask|engine-preferred)$/.test(path)) {
      sent.push([path, await request.clone().json()]);
    }
    const response = await originalFetch.call(window, input, init);
    if (path === '/api/engine' && suggest) {
      // A made-up Engine reply: Chat is Automatic, and its ratings suggest Coder 14B over Big 27B.
      const engine = await response.json();
      engine.roles.chat.source = 'auto';
      engine.preferred.chat = ['maker/big-27b', 'maker/coder-14b'];
      engine.ratings.roles.chat = {count: 14, suggest: {model: 'maker/coder-14b', name: 'Coder 14B', answers: 14},
        models: [{model: 'maker/coder-14b', name: 'Coder 14B', good: 7, bad: 0, score: 100},
                 {model: 'maker/big-27b', name: 'Big 27B', good: 3, bad: 4, score: 43}]};
      return new Response(JSON.stringify(engine), {headers: {'Content-Type': 'application/json'}});
    }
    return response;
  };
  const last = path => [...sent].reverse().find(([where]) => where === path)?.[1];
  const count = path => sent.filter(([where]) => where === path).length;
  function type(field, value) {
    field.value = value;
    field.dispatchEvent(new Event('input', {bubbles: true}));
  }
  const pressed = button => button.getAttribute('aria-pressed') === 'true';

  try {
    // General: an answer has a thumbs up, a thumbs down, then Retry with the stronger model, in one row.
    $('navGeneral').click();
    const thread = $('generalThread');
    type($('generalQuestion'), 'What is a p-value?');
    await waitFor(() => !$('generalSend').disabled, 'General Send did not become available');
    $('generalSend').click();
    await waitFor(() => thread.querySelector('.turn .answer-tools .rate'), 'The General answer has no rating buttons');
    const tools = thread.querySelector('.turn .answer-tools');
    const [good, bad] = tools.querySelectorAll('.rate button');
    check(good.getAttribute('aria-label') === 'Good answer' && bad.getAttribute('aria-label') === 'Bad answer',
      'The rating buttons are not labeled');
    check(!pressed(good) && !pressed(bad), 'A rating starts pressed');
    check(tools.querySelector(':scope > button')?.textContent === 'Retry with the stronger model',
      'Retry is not beside the rating buttons');

    good.click();
    await waitFor(() => count('/api/rate') === 1 && pressed(good), 'Thumbs up did not save');
    const first = last('/api/rate');
    check(first.rating === 'good' && first.page === 'general' && first.role === 'chat' &&
      first.model === 'maker/big-27b' && first.name === 'Big 27B', 'Thumbs up sent ' + JSON.stringify(first));
    check(first.question === 'What is a p-value?' && first.answer.length > 0 && first.key,
      'The rating lacks the question, answer or key');
    good.click();
    await waitFor(() => count('/api/rate') === 2 && !pressed(good), 'Clicking again did not take it back');
    check(last('/api/rate').rating === null && last('/api/rate').key === first.key, 'Taking it back sent the wrong thing');

    bad.click();
    await waitFor(() => count('/api/rate') === 3 && pressed(bad), 'Thumbs down did not save');
    const why = () => [...thread.querySelectorAll('.turn .why button')];
    await waitFor(() => why().length === 4, 'A thumbs down offers no reasons');
    check(why().map(node => node.textContent).join() === 'Wrong,Not from my notes,Too long,Missed the question',
      'The reasons are ' + why().map(node => node.textContent));
    why()[2].click();
    await waitFor(() => count('/api/rate') === 4 && pressed(why()[2]), 'Picking a reason did not save it');
    check(last('/api/rate').rating === 'bad' && last('/api/rate').reason === 'Too long', 'The reason was not sent');

    // Code: Think harder is in the composer, on for one question; the answer can be rated as Code's.
    $('navCode').click();
    await waitFor(() => !$('codeQuestion').disabled, 'Code did not load');
    const chip = $('codeThinkHarder');
    check(chip && chip.textContent === 'Think harder' && chip.form === $('codeForm'), 'Code has no Think harder');
    chip.click();
    type($('codeQuestion'), 'Explain recursion');
    $('codeQuestion').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await waitFor(() => document.querySelector('#codeThread .turn .rate'), 'The Code answer has no rating buttons');
    check(last('/api/code-ask').harder === true, 'Think harder was not sent: ' + JSON.stringify(last('/api/code-ask')));
    check(!pressed(chip), 'Think harder stayed on after sending');
    document.querySelector('#codeThread .turn .rate button').click();
    await waitFor(() => count('/api/rate') === 5, 'The Code thumbs up did not save');
    check(last('/api/rate').page === 'code' && last('/api/rate').rating === 'good', 'The Code rating sent the wrong page');

    // Engine: Your ratings shows the totals; Export downloads a JSONL file.
    $('navEngine').click();
    await waitFor(() => /2\s*rated answers/.test($('ratingsTotals')?.textContent || ''), 'Your ratings does not show 2');
    check(/1\s*good/.test($('ratingsTotals').textContent) && /1\s*bad/.test($('ratingsTotals').textContent),
      'The totals are ' + $('ratingsTotals').textContent);
    const downloads = [], click = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () { downloads.push(this.download); };
    try {
      $('ratingsExport').click();
      await waitFor(() => downloads.length === 1, 'Export did not download');
    } finally {
      HTMLAnchorElement.prototype.click = click;
    }
    check(downloads[0] === 'spectre-ratings.jsonl', 'Export saved ' + downloads[0]);

    // A suggestion only offers: Move it to first saves the new order; Not now hides it.
    suggest = true;
    $('engineCheck').click();
    const card = () => document.querySelector('#engineRoles [data-role="chat"]');
    await waitFor(() => card()?.querySelector('.suggest'), 'The Chat card shows no suggestion');
    check(/Coder 14B/.test(card().querySelector('.learned').textContent) &&
      /7 good · 0 bad · 100%/.test(card().querySelector('.learned').textContent), 'The learned scores are missing');
    check(/Move it to first\?/.test(card().querySelector('.suggest').textContent), 'The suggestion does not ask');
    check(count('/api/engine-preferred') === 0, 'The order changed before a click');
    [...card().querySelectorAll('.suggest button')].find(node => node.textContent === 'Move it to first').click();
    await waitFor(() => count('/api/engine-preferred') === 1, 'Move it to first did not save');
    check(JSON.stringify(last('/api/engine-preferred')) === JSON.stringify({role: 'chat',
      models: ['maker/coder-14b', 'maker/big-27b']}), 'Move it to first sent ' + JSON.stringify(last('/api/engine-preferred')));
    $('engineCheck').click();   // the made-up Engine reply brings the suggestion back
    await waitFor(() => card()?.querySelector('.suggest'), 'The suggestion did not come back for Not now');
    [...card().querySelectorAll('.suggest button')].find(node => node.textContent === 'Not now').click();
    await waitFor(() => count('/api/ratings-not-now') === 1, 'Not now was not sent');
    check(last('/api/ratings-not-now').role === 'chat', 'Not now named the wrong role');
    suggest = false;

    // Clear asks first. Saying no keeps everything; saying yes clears.
    const confirm = window.confirm, asked = [];
    try {
      window.confirm = message => { asked.push(message); return false; };
      $('ratingsClear').click();
      check(asked.length === 1 && /can’t be undone/.test(asked[0]), 'Clear did not ask first: ' + asked[0]);
      check(count('/api/ratings-clear') === 0, 'Clear went ahead after No');
      window.confirm = () => true;
      $('ratingsClear').click();
      await waitFor(() => /0\s*rated answers/.test($('ratingsTotals').textContent), 'Clear did not clear the totals');
    } finally {
      window.confirm = confirm;
    }
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
