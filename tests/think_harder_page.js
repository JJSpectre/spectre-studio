// Automatic models M8 (user, 2026-12-14), from the approved mockup: Think harder in the composer (on for one
// question, off again after sending) and "Retry with the stronger model" under an answer. Run on the scratch
// server (docs/private/tools/run_page_test.py) at 1360x860 and 690x510, with its made-up model. Checked on
// General, where no index is needed; Chat and Projects have the same chip and send harder the same way.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  async function waitFor(predicate, message) {
    const deadline = performance.now() + 10000;
    while (!predicate()) {
      check(performance.now() < deadline, message);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }
  const $ = id => document.getElementById(id);
  const asked = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const request = new Request(input, init);
    if (new URL(request.url).pathname === '/api/general-ask') asked.push(await request.clone().json());
    return originalFetch.call(window, input, init);
  };
  function type(field, value) {
    field.value = value;
    field.dispatchEvent(new Event('input', {bubbles: true}));
  }

  try {
    for (const id of ['thinkHarder', 'generalThinkHarder', 'projectThinkHarder']) {
      const chip = $(id);
      check(chip && chip.textContent === 'Think harder' && chip.getAttribute('aria-pressed') === 'false',
        id + ' is missing or starts on');
      check(chip.form && chip.form.querySelector('button[type=submit]'), id + ' is not in a composer');
    }

    $('navGeneral').click();
    const question = $('generalQuestion'), send = $('generalSend'), chip = $('generalThinkHarder');
    const thread = $('generalThread');
    const answers = () => thread.querySelectorAll('.turn .answer:not(.error)').length;
    const retries = () => [...thread.querySelectorAll('.answer-tools > button')];   // not the rating thumbs

    // Think harder: pressed for one question, sent with it, then off again. A harder answer offers no retry.
    chip.click();
    check(chip.getAttribute('aria-pressed') === 'true', 'Think harder did not turn on');
    type(question, 'Prove the sample mean is unbiased');
    await waitFor(() => !send.disabled, 'Send did not become available');
    send.click();
    await waitFor(() => answers() === 1, 'The first answer did not arrive');
    check(asked[0].harder === true, 'The question was not sent with harder: ' + JSON.stringify(asked[0]));
    check(chip.getAttribute('aria-pressed') === 'false', 'Think harder stayed on after sending');
    check(retries().length === 0, 'A Think harder answer offers a retry');

    // An ordinary answer offers Retry with the stronger model, which asks the same question with harder.
    type(question, 'What is a p-value?');
    await waitFor(() => !send.disabled, 'Send did not become available again');
    send.click();
    await waitFor(() => answers() === 2 && retries().length === 1, 'The second answer has no retry button');
    check(!('harder' in asked[1]), 'An ordinary question was sent with harder');
    check(retries()[0].textContent === 'Retry with the stronger model', 'The retry button says ' + retries()[0].textContent);
    retries()[0].click();
    await waitFor(() => answers() === 3, 'Retry did not ask again');
    check(asked[2].question === 'What is a p-value?' && asked[2].harder === true,
      'Retry sent ' + JSON.stringify(asked[2]));
    check(retries().length === 0, 'The retry button stayed, or the stronger answer offers another');
    check(thread.querySelectorAll('.turn').length === 3, 'Both answers do not stay in the thread');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
