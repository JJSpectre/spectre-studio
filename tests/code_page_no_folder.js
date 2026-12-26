// Inject as /test.js on a desktop-enabled scratch server with a fake model.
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

  const turns = [];
  const originalFetch = window.fetch;
  window.fetch = async function (input, init) {
    const request = new Request(input, init);
    if (new URL(request.url).pathname !== '/api/code-ask') {
      return originalFetch.call(window, input, init);
    }
    const body = await request.clone().json();
    const response = await originalFetch.call(window, request);
    turns.push({body, status: response.status, reply: await response.clone().json()});
    return response;
  };

  try {
    document.getElementById('navChat').click();
    const nav = [...document.querySelectorAll('nav[aria-label="Chat pages"] button:not([hidden])')];
    const index = nav.findIndex(button => button.textContent.trim() === 'Code');
    check(index >= 0, 'Code is missing from the Chat pages');
    check(nav[index - 1]?.id === 'tabChat' && nav[index + 1]?.id === 'navProjects',
          'Expected Code between Chat and Projects');
    nav[index].click();
    const page = document.getElementById('codePage');
    check(page?.getClientRects().length && nav[index].getAttribute('aria-current') === 'page',
          'Code did not open');

    const question = page.querySelector('textarea');
    const send = question?.form?.querySelector('button[type="submit"]');
    check(question && send, 'Code needs a question field and Send button');
    const prompts = ['What does len([]) return?', 'Why does it return that value?'];
    for (const [i, prompt] of prompts.entries()) {
      question.value = prompt;
      question.dispatchEvent(new Event('input', {bubbles: true}));
      await waitFor(() => !send.disabled, 'Send stayed disabled without a folder');
      send.click();
      await waitFor(() => turns.length > i, 'Send did not complete a Code request');
      const {body, status, reply} = turns[i];
      check(status === 200 && reply.answer, 'Code request did not return an answer');
      check(body.question === prompt, 'Sent the wrong question');
      check(body.workspace_id == null && !('ask_file' in body), 'Sent a workspace or file');
      check((body.use_tools ?? false) === false, 'Enabled workspace tools');
      check((body.search_notes ?? false) === false, 'Enabled notes');
      if (i === 0) {
        check(body.conversation_id == null, 'First turn reused a conversation');
        check(typeof reply.conversation_id === 'string' && reply.conversation_id.length > 0,
              'First reply needs a conversation ID');
      } else {
        check(body.conversation_id === turns[0].reply.conversation_id,
              'Follow-up lost the first conversation ID');
      }
      await waitFor(() => page.querySelectorAll('.answer')[i]?.innerText.includes(reply.answer),
                    'The answer did not appear in its turn');
    }
    check(turns.length === 2, 'Expected one Code request per Send');

    document.getElementById('navChat').click();
    const source = document.getElementById('source');   // new chats start in Ask anything
    source.value = 'notes';
    source.dispatchEvent(new Event('change', {bubbles: true}));
    const mode = document.getElementById('mode');
    check(mode.getClientRects().length && !mode.disabled, 'Chat mode picker is unavailable');
    // Code and Agent left Chat in C7f; Chat's own modes still switch.
    for (const value of ['solve', 'explain']) {
      mode.value = value;
      mode.dispatchEvent(new Event('change', {bubbles: true}));
      check(mode.value === value, 'Could not select Chat mode: ' + value);
    }
    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.fetch = originalFetch;
  }
})();
