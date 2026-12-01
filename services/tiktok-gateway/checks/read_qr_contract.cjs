// Runs only on the local, compiled etrnkz source tree. All inputs are synthetic.
const assert = require("node:assert/strict");
const net = require("node:net");
const path = require("node:path");

// Fail closed if a candidate ever tries to open a real socket during the probe.
net.Socket.prototype.connect = function () {
  throw new Error("Network disabled in QR compatibility probe");
};
globalThis.fetch = () => { throw new Error("Network disabled in QR compatibility probe"); };

const { TikTokClient } = require(path.resolve(process.argv[2], "dist", "client.js"));

function fixture(data, expectedPath = "/passport/web/qr/check_status/") {
  const client = new TikTokClient({ deviceId: "fixture-device", odinId: "fixture-odin" });
  // Only transport and URL generation are substituted. The QR status parser,
  // its mutation of client state and its return object come from the candidate.
  client.buildUrl = (pathname) => pathname;
  client.request = async (pathname) => {
    assert.equal(pathname, expectedPath);
    return { data };
  };
  return client;
}

async function inspect() {
  const start = fixture(
    { token: "fixture", scan_url: "https://example.invalid/scan", expire_time: "60" },
    "/passport/web/qr/get_code/"
  );
  const qr = await start.getLoginQrCode();
  assert.equal(qr.token, "fixture");
  assert.equal(qr.qrCodeUrl, "https://example.invalid/scan");
  assert.equal(qr.expireTime, 60);
  for (const status of ["waiting", "scanned", "expired"]) {
    const client = fixture({ status });
    const result = await client.checkLoginQrCode("fixture");
    assert.equal(result.status, status);
    assert.equal(client.isLoggedIn, false);
  }
  const noSessionClient = fixture({ status: "confirmed" });
  const incomplete = await noSessionClient.checkLoginQrCode("fixture");
  assert.equal(incomplete.status, "confirmed");
  assert.equal(incomplete.sessionId, undefined);
  assert.equal(incomplete.user, undefined);

  const account = "123456";
  const client = fixture({
    status: "confirmed", session_key: "fixture-only", user_info: { uid: account }
  });
  const result = await client.checkLoginQrCode("fixture");
  assert.equal(result.user.id, account);
  assert.equal(result.cookies.sessionid, "fixture-only");

  // Check separately whether a failed REST inbox can serve as proof of access.
  const dm = client._getDmRestClient();
  await dm.init();
  dm.makeRequest = async () => null;
  const noResponse = await dm.getConversations();
  dm.makeRequest = async () => Buffer.from(dm.DmRestResponse.encode({ statusCode: 1 }).finish());
  const rejectedInbox = await dm.getConversations();
  assert.deepEqual(noResponse, []);
  assert.deepEqual(rejectedInbox, []);

  // Only the local Python checker sees this synthetic payload. It reports
  // field names, never field values.
  process.stdout.write(JSON.stringify({
    fixtureResult: result,
    confirmedWithoutSession: noSessionClient.isLoggedIn && !incomplete.sessionId,
    deviceUsedAsFallbackUser: dm.config.uid === dm.config.deviceId && dm.config.uid !== account,
    unavailableLooksEmpty: noResponse.length === 0 && rejectedInbox.length === 0
  }));
}
inspect().catch((error) => { console.error(error.message); process.exitCode = 1; });
