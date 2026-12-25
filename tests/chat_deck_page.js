// Inject as /test.js on a scratch server with FAKE_MODELS=engine and its own empty saved_chats.
// Redesign D2 (approved 2026-12-12, mockups/mockup-chat-technical.html): Chat's status strip, the
// new-chat deck and the run inspector. The answer is faked in the page, so nothing is searched and no
// model runs. Run at 1360x860 (inspector beside the answer) and 690x510 (inside each answer).
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);
  const check = (condition, message) => { if (!condition) throw new Error(message); };
  const shown = node => Boolean(node && node.checkVisibility({visibilityProperty: true}));
  async function waitFor(predicate, message) {
    const deadline = performance.now() + 10000;
    while (!predicate()) {
      check(performance.now() < deadline, message);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const text = id => document.getElementById(id)?.textContent || '';
  const wide = innerWidth >= 1120;

  const answer = {
    answer: 'A lookup checks one bucket [1]. Bounded load keeps it short [2].', reasoning: '', tools: [], model: 'Big 27B',
    sources: [{name: 'Made-up course/notes.md', text: 'A made-up passage about buckets.', match: 'both'},
              {name: 'Made-up course/lecture.pdf (PDF page 6)', text: 'A made-up passage about load.', match: 'meaning',
               page_start: 6, page_end: 6}],
    searched: {label: 'Made-up course', files: []},
    timing: {model_setup: 0.1, retrieval: 0.21, answer: 6.0, first_word: 2.0, tokens_per_second: 30.0,
             usage: {prompt: 900, answer: 120, total: 1020}},
    chat: {id: '20261212-080000-madeup', title: 'Why is lookup fast?', questions: 1, mode: 'explain',
           library: {id: 'unsorted', name: 'Unsorted'}, scope: {id: 'course:Made-up course', label: 'Made-up course'},
           created: '2026-12-12T08:00:00', updated: '2026-12-12T08:00:00', images: 0}};
  const originalFetch = window.fetch;
  let asked = 0;
  window.fetch = async function (input, init) {
    if (new URL(typeof input === 'string' ? input : input.url, location.href).pathname === '/api/ask') {
      asked++;
      return new Response(JSON.stringify(answer), {status: 200, headers: {'Content-Type': 'application/json'}});
    }
    return originalFetch.call(window, input, init);
  };

  try {
    document.getElementById('navChat').click();
    // New chats start in Ask anything; the notes deck shows once the library is chosen.
    const source = document.getElementById('source');
    check(source.value === 'general', 'A new chat does not start in Ask anything');
    source.value = 'notes';
    source.dispatchEvent(new Event('change', {bubbles: true}));
    const strip = document.getElementById('chatStrip');
    await waitFor(() => strip.textContent.includes('Big 27B'), 'the status strip does not name Chat’s model');
    check(shown(strip), 'the status strip is not shown on Chat');
    await waitFor(() => strip.textContent.includes('32,768'), 'the strip does not show the loaded context');
    check(strip.textContent.includes('loaded'), 'the strip does not say the model is loaded');
    // Chat starts on All libraries since 2026-12-14.
    check(strip.textContent.includes('All libraries'), 'the strip does not show what is searched');
    check(window.innerWidth < 1260 || /nomic-embed-text-v1\.5/.test(strip.textContent), 'the strip does not name the embedder');

    const deck = document.getElementById('welcome');
    check(shown(deck), 'the new-chat deck is not shown');
    check(deck.querySelectorAll('.stage').length === 6, 'the pipeline does not have six stages');
    await waitFor(() => text('chatCoverage').includes('Made-up course'), 'coverage does not list the course');
    check(/starters\.toml/.test(text('chatStarterPanel')), 'without starter files, the deck does not say how to add them');
    await waitFor(() => /No saved chats/.test(text('chatRecent')), 'recent chats do not say there are none yet');

    document.getElementById('navCode').click();
    check(!shown(strip), 'the status strip shows on the Code page');
    document.getElementById('navChat').click();

    const box = document.getElementById('question');
    box.value = 'Why is lookup fast?';
    box.dispatchEvent(new Event('input', {bubbles: true}));
    box.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    await waitFor(() => document.querySelector('.turn .run-chips'), 'the answer has no run facts under it');
    check(asked === 1, 'the question was not asked once');
    check(!shown(deck), 'the deck still shows after an answer');
    const chips = document.querySelector('.turn .run-chips').textContent;
    check(chips.includes('2 sources') && chips.includes('30 tok/s'), 'the run facts under the answer are wrong: ' + chips);

    const inspector = document.getElementById('runInspector'), inline = document.querySelector('.turn .run-inline');
    const details = wide ? inspector : inline;
    if (wide) {
      check(shown(inspector), 'the run inspector is not beside the answer');
      check(!shown(inline), 'the answer repeats the inspector inline');
    } else {
      check(!shown(inspector), 'the run inspector shows in a narrow window');
      check(shown(inline), 'a narrow answer has no Run details');
      inline.open = true;
    }
    const passages = [...details.querySelectorAll('.run-passages li')].map(item => item.textContent);
    check(passages.length === 2 && passages[0].includes('both') && passages[1].includes('meaning') &&
          passages[1].includes('PDF page 6'), 'the passages used are wrong: ' + passages.join(' | '));
    const readouts = details.querySelector('.run-timing').textContent;
    check(readouts.includes('0.21 s') && readouts.includes('2.0 s') && readouts.includes('30 tok/s'),
          'the timing readouts are wrong: ' + readouts);
    check(details.querySelector('.run-context').textContent.includes('1,020 of 32,768'), 'context use is not shown');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
