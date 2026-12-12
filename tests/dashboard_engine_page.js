// Inject as /test.js on a scratch server with FAKE_MODELS=engine. Redesign D4 (mockup approved
// 2026-12-12, mockups/mockup-d4-dashboard-engine.html): the Dashboard's status strip, library meters,
// GPU ring gauges and top-courses panel; the Engine's status strip, role cards with context gauges and
// one card per installed model. Run at 1360x860 and 690x510.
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

  try {
    // Dashboard
    document.getElementById('navDashboard').click();
    const strip = document.getElementById('homeStrip');
    check(shown(strip), 'the Dashboard has no status strip');
    await waitFor(() => /Connected/.test(text('homeLm')), 'the strip does not say the model server is connected');
    await waitFor(() => /Big 27B/.test(text('homeChatModel')), 'the strip does not name Chat’s model');
    check(/32,768/.test(text('homeChatModel')), 'the strip does not show Chat’s loaded context');
    await waitFor(() => /1 course/.test(text('homeIndex')), 'the strip does not count the indexed courses');
    check(strip.contains(document.getElementById('homeOcr')) && strip.contains(document.getElementById('homeChecked')),
          'OCR and Index checked are not in the strip');
    check(!document.querySelector('#dashboardPage .panel #homeLm'), 'the old System Status panel is still there');
    await waitFor(() => document.querySelector('#homeList .meter'), 'libraries have no passage meters');
    await waitFor(() => /Made-up course/.test(text('homeCourses')), 'the top-courses panel does not list the course');
    check(document.querySelector('#homeCourses .meter'), 'top courses have no meters');
    await waitFor(() => document.querySelector('#homeGpus .ring, #homeGpus .gpu-state'), 'no GPU gauges or GPU message');
    const gauge = document.querySelector('#homeGpus .ring');
    if (gauge) check(/%$/.test(gauge.querySelector('text').textContent.trim()), 'a GPU gauge does not show a percentage');
    const panel = document.querySelector('#dashboardPage .instr');
    check(panel && getComputedStyle(panel).backgroundColor === 'rgb(17, 29, 43)', 'Dashboard panels are not instrument panels');

    // Engine
    document.getElementById('navEngine').click();
    const engineStrip = document.getElementById('engineStrip');
    await waitFor(() => /2 loaded of 3/.test(engineStrip.textContent), 'the Engine strip does not count loaded models');
    check(/Fake Runtime/.test(engineStrip.textContent), 'the Engine strip does not name the backend');
    check(innerWidth <= 1259 || /nomic-embed-text-v1\.5/.test(engineStrip.textContent), 'the Engine strip does not name the notes-search model');
    const role = name => document.querySelector(`#engineRoles [data-role="${name}"]`);
    check(role('chat').classList.contains('instr'), 'the Chat default is not a card');
    check(role('chat').querySelector('.ring text')?.textContent === '32K', 'the Chat card’s gauge does not show 32K loaded');
    check(/max 262,144/.test(role('chat').textContent), 'the Chat card does not show the maximum context');
    const cards = [...document.querySelectorAll('#engineModels .model-panel')];
    check(cards.length === 3, 'there is not one card per installed model');
    const big = cards.find(card => card.textContent.includes('Big 27B'));
    const readouts = [...big.querySelectorAll('.readout b')].map(item => item.textContent);
    check(readouts.join('|') === '17.7 GB|27B|Q4_K_M', 'the Big 27B readouts are wrong: ' + readouts.join('|'));
    check(/32,768 \/ 262,144/.test(big.querySelector('.ctx').textContent), 'the Big 27B context bar is wrong');
    const coder = cards.find(card => card.textContent.includes('Coder 14B'));
    check(/up to 131,072/.test(coder.querySelector('.ctx').textContent), 'the unloaded model does not show its maximum context');
    check(coder.querySelector('button').textContent === 'Load…', 'the unloaded model has no Load button');
    check(document.documentElement.scrollWidth <= innerWidth, 'the page scrolls sideways');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  }
})();
