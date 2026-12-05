# Scoped TikTok archive transfer (review only)

Not a release. Do not run the plaintext staging variant on production where the shared application credential is a PostgreSQL superuser. A separate ordinary role is not isolation from a superuser. This utility is intentionally not wired into the CRM, GitHub CI,
or any periodic job. No right to write, role grant, activation, deletion, or
customer data transfer is implied by the utility. Use only on the two approved
Railway hosts, under the approved environment and exact tenant + account.

Prerequisites:
- Verified scoped SQLite and manifest remain in the protected Sandbox archive directory.
  Obtain only the expected SHA-256 (two hex digests) and byte counts inside
  Sandbox; never output the manifest or SQLite bytes. Validated source files and
  scoped verification are both required. Keep backup role/database access private;
  the archive is a tenant-scoped backup blob, not an application data table.
- Provision the separate reviewed SQL schema with the authorized backup/Worker
  credential or an archive owner role. No PUBLIC grants. If provisioning under
  a separate owner, use explicit USAGE and only INSERT + SELECT for the authorized
  backup operator principal; it also needs PostgreSQL TEMP. No broad app grants,
  no default/shared tenant grants, no use by browser/API query routes. Verify
  effective grants first (including existing roles and membership). If existing
  Worker credentials are privileged/shared, this table is **platform operations
  only**; decide whether that role is acceptable before enabling. Never expose
  DB data or credential in an operator tool result.
- Each Railway host runs `cert --output /.../new-exclusive-private-dir` once.
  Exchange only public PEM (check SHA-256 of full DER over the trusted Railway
  operator channel). Both keys remain on their own host with mode 0600. Keep
  them in temporary proved-private directories. A one-day cert does not
  authorize a second attempt. Delete only these checked temporary key directories
  after the operation, not the source archive.
- Stage the same three reviewed Python scripts on both hosts, hash checked, in
  a private temporary location. Transfer executable source and public certs only,
  never archive bytes via CLI, user desktop, port forwarding, or stdout.
- In Worker use its existing `/opt/venv/bin/python`. For `receive` pass an unused
  high port and the Worker's exact private literal address from its own
  `RAILWAY_PRIVATE_DOMAIN`. Do not create a domain, proxy or open a public
  firewall port. The script will not bind wildcard, non-private, or another
  service's address. Run a bounded operator session; no background process
  survives completion. Run `send` in Sandbox to that literal/pinned listener.
  Both sides require exact scope, both expected digests, local cert/key and
  pinned peer PEM. Archive path only goes to the sender.
- After ACK, independently check only tenant/account-bound row count, hashes,
  size, and expiry. If ACK fails, query that exact receipt first; a failed ACK
  does not prove rollback. The primary key includes the tenant/account and
  both hashes, so a deliberate re-run with freshly minted certs is idempotent
  for identical bytes. Do not use a second active listener or bypass expired
  retention. No auto-deletion is implemented; follow the authorized expiry
  workflow for temporary backup copies.
- The receiver uses PostgreSQL extended protocol with binary COPY into a local
  temporary table. Sensitive archive bytes are not sent as SQL text or query
  binds, and app exceptions are redacted; confirm effective DB/proxy observability
  practices do not capture COPY/TLS payloads before operating. Seal means scope,
  exact byte digests, and transactional verification; database at-rest controls
  must be verified separately. This procedure does not import into application
  history or justify stopping any shared infrastructure.
