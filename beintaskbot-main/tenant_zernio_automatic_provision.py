"""Explicit offline schema provisioning. Does not arm a sender."""
from argparse import ArgumentParser

from tenant_zernio_automatic_queue import provision,ready
from tenant_zernio_automatic_history import provision as history_provision, ready as history_ready
from tenant_zernio_permanent_retirement import is_permanently_retired
from tenant_zernio_webhook import configured_receiver


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--repeat-close",action="store_true",help="Allow system-owned TikTok closures")
    parser.add_argument("--apply",action="store_true",help="Create the idempotent queue schema")
    args=parser.parse_args()
    receiver=configured_receiver()
    if receiver is None:
        raise SystemExit("Exact active receiver configuration required.")
    from tenant_platform_core import _connect
    with _connect() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='2s'")
        cur.execute("SET LOCAL statement_timeout='12s'")
        if not is_permanently_retired(cur,(*receiver.scope,receiver.account_id)):
            raise SystemExit("Verified single-sender fence required.")
        if args.apply:
            provision(cur)
            history_provision(cur)
            if args.repeat_close:
                from tenant_zernio_direct_work import provision_repeat_close
                provision_repeat_close(cur)
            conn.commit()
        print("TikTok Direct automatic queue:", "ready" if ready(cur) else "not provisioned")
        print("TikTok Direct automatic history:", "ready" if history_ready(cur) else "not provisioned")


if __name__=="__main__":
    main()
