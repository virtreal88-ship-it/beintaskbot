const assert = require('node:assert/strict');
const {fixture, server, message, launch, dialog} = require('./visible_media_fixture.cjs');

const groupConversation = '123456789@g.us';
const phone = '+12025550101';
const incoming = (id, fields = {}) => ({
  ...message(id, 'text'),
  direction: 'incoming',
  author_type: 'participant',
  author_name: 'Test sender',
  body: 'Test message',
  participant_jid: '12345678901@lid',
  provider_message_id: id,
  source_conversation_id: groupConversation,
  ...fields,
});
const reply = incoming('quoted-reply', {
  direction: 'outgoing', author_type: 'operator', quoted_provider_message_id: 'has-phone',
});

async function checkGroup(browser, width) {
  const srv = server();
  const rows = [incoming('has-phone', {participant_phone: phone}), incoming('only-lid'), reply];
  const f = await fixture(browser, srv, {width, messages: rows});
  try {
    Object.assign(f.state.dialog, {conversation_id: groupConversation, customer_kind: 'group', customer_name: 'Test group'});
    f.state.readThroughId = null;
    await f.open();
    const authorPhone = f.page.locator('[data-message-id="has-phone"] .operator-message-participant-phone');
    const quote = f.page.locator('[data-message-id="quoted-reply"] .operator-quote');
    const quoteAuthor = quote.locator('.operator-quote-author');
    await authorPhone.waitFor();
    assert.equal(await authorPhone.innerText(), `· ${phone}`);
    assert.equal(await quoteAuthor.innerText(), `Test sender · ${phone}`);
    assert.equal(await f.page.locator('[data-message-id="only-lid"] .operator-message-participant-phone').count(), 0);
    await f.page.locator('[data-message-id="has-phone"]').evaluate(article => {
      article.scrollIntoView = () => { article.dataset.quoteWasOpened = 'true'; };
    });
    await quote.click();
    assert.equal(await f.page.locator('[data-message-id="has-phone"]').getAttribute('data-quote-was-opened'), 'true');

    // A new visible copy contradicts the existing phone in the next history response.
    delete rows[0].participant_phone;
    rows.push(incoming('new-message'));
    f.state.lastMessageId = 'new-message';
    await f.page.evaluate(() => window.tenantOperator.refresh());
    await f.page.locator('[data-message-id="new-message"]').waitFor();
    assert.equal(await authorPhone.count(), 0);
    assert.equal(await quoteAuthor.innerText(), 'Test sender');
    assert.equal(srv.paidOrSend, 0);
    assert.deepEqual(f.errors, []);
  } finally {
    await f.context.close();
  }
}

async function checkDirect(browser) {
  const srv = server();
  const rows = [incoming('has-phone', {
    source_conversation_id: dialog.conversation_id, author_type: 'customer', participant_phone: phone,
  }), {...reply, source_conversation_id: dialog.conversation_id}];
  const f = await fixture(browser, srv, {messages: rows});
  try {
    f.state.readThroughId = null;
    await f.open();
    const author = f.page.locator('[data-message-id="has-phone"] .operator-message-origin');
    const quote = f.page.locator('[data-message-id="quoted-reply"] .operator-quote-author');
    assert.equal(await author.innerText(), 'Test sender');
    assert.equal(await quote.innerText(), 'Test sender');
    assert.equal(await f.page.locator('.operator-message-participant-phone').count(), 0);
    assert.equal(srv.paidOrSend, 0);
    assert.deepEqual(f.errors, []);
  } finally {
    await f.context.close();
  }
}

(async () => {
  const browser = await launch();
  try {
    for (const width of [390, 1280]) await checkGroup(browser, width);
    await checkDirect(browser);
    console.log('PASS group author phone, quote and private chat in Chromium');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
