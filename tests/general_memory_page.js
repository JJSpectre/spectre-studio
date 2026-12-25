// Run with the scratch server and a fresh temporary LOCALAPPDATA.
(async () => {
  const result = document.createElement('output');
  result.id = 'page-test-result';
  document.body.append(result);

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }

  async function waitFor(predicate, message) {
    const deadline = performance.now() + 15000;
    while (!predicate()) {
      check(performance.now() < deadline, message);
      await new Promise(resolve => setTimeout(resolve, 25));
    }
  }

  async function savedTexts() {
    const token = document.querySelector('meta[name="study-token"]').content;
    const response = await fetch('/api/memories', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Study-Token': token},
      body: '{}',
    });
    check(response.ok, 'Could not read saved memories');
    const {memories} = await response.json();
    return memories.map(entry => entry.text);
  }

  const originalConfirm = window.confirm;
  try {
    document.getElementById('navChat').click();
    document.getElementById('chatOptions').click();
    const open = [...document.querySelectorAll('#chatOptionsMenu button')]
      .find(button => button.textContent.trim() === 'Saved memories');
    check(open, 'Saved memories is missing from Chat');
    open.click();

    const dialog = document.querySelector('dialog[open]');
    check(dialog, 'Memory dialog did not open');
    const field = dialog.querySelector('textarea');
    const save = dialog.querySelector('button[type="submit"]');
    const list = dialog.querySelector('ul');
    const initial = 'Use Python for examples.';
    const edited = 'Use Python for examples and include expected output.';
    const row = text => [...list.querySelectorAll('li')]
      .find(item => item.querySelector('p')?.textContent === text);
    const action = (item, label) => [...item.querySelectorAll('button')]
      .find(button => button.textContent.trim() === label);

    check((await savedTexts()).length === 0, 'The scratch profile is not empty');
    check(save.disabled, 'Save is enabled for an empty memory');

    field.value = initial;
    field.dispatchEvent(new Event('input', {bubbles: true}));
    save.click();
    await waitFor(() => row(initial), 'Saved memory did not appear');
    check((await savedTexts())[0] === initial, 'New memory was not persisted');

    action(row(initial), 'Edit').click();
    check(field.value === initial, 'Edit did not load the saved text');
    field.value = edited;
    field.dispatchEvent(new Event('input', {bubbles: true}));
    save.click();
    await waitFor(() => row(edited) && !row(initial), 'Edit did not replace the row');
    const afterEdit = await savedTexts();
    check(afterEdit.length === 1 && afterEdit[0] === edited, 'Edit was not persisted');

    let confirmationShown = false;
    window.confirm = () => {
      confirmationShown = true;
      return false;
    };
    action(row(edited), 'Delete').click();
    check(confirmationShown, 'Delete did not ask for confirmation');
    check(row(edited) && (await savedTexts())[0] === edited,
      'Cancelling deletion did not preserve the memory');

    window.confirm = () => true;
    action(row(edited), 'Delete').click();
    await waitFor(() => !row(edited), 'Confirmed deletion did not remove the row');
    check((await savedTexts()).length === 0, 'Deleted memory is still stored');

    result.textContent = 'PASS';
  } catch (error) {
    result.textContent = 'FAIL: ' + error.message;
  } finally {
    window.confirm = originalConfirm;
  }
})();
