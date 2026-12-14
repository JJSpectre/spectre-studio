// Automatic models M5 (user, 2026-12-14): opening the Code page, or attaching an image in Chat, asks the
// server to load an Automatic role's model early. Run on the scratch server (docs/private/tools/run_page_test.py)
// at 1360x860 and 690x510. The fetch wrapper only records requests; they still reach the scratch server.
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
  const warms = [];
  const fetchBefore = window.fetch;
  window.fetch = (url, options) => {
    if (String(url).endsWith('/api/model-warm')) warms.push(JSON.parse(options.body).for);
    return fetchBefore(url, options);
  };

  try {
    await waitFor(() => !busy, 'The page did not finish starting');
    $('navCode').click();
    check($('shell').dataset.page === 'codePage', 'The Code page did not open');
    await waitFor(() => warms.includes('code'), 'Opening the Code page did not ask to load its model early');

    $('navChat').click();
    // Attach a small PNG through the hidden file field, as the Attach menu does.
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 8;
    const blob = await new Promise(done => canvas.toBlob(done, 'image/png'));
    const files = new DataTransfer();
    files.items.add(new File([blob], 'slide.png', {type: 'image/png'}));
    $('imageFile').files = files.files;
    $('imageFile').dispatchEvent(new Event('change', {bubbles: true}));
    await waitFor(() => !$('attachments').hidden, 'The image was not attached');
    await waitFor(() => warms.includes('image'), 'Attaching an image did not ask to load a model that reads images');
    check(warms.filter(kind => kind === 'image').length === 1, 'One image asked more than once');
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL ' + error.message;
  } finally {
    window.fetch = fetchBefore;
  }
})();
