"""Check the pinned vendors' direct QR-to-DM handoff offline. Exit 2 means blocked."""

import argparse
import json
import subprocess
import sys
from dataclasses import MISSING, fields
from pathlib import Path
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qr-root", required=True, type=Path, help="compiled etrnkz checkout")
    parser.add_argument("--dm-root", required=True, type=Path, help="Kreatix source checkout")
    args = parser.parse_args()
    qr_check = Path(__file__).with_name("read_qr_contract.cjs")
    run = subprocess.run(
        ["node", str(qr_check), str(args.qr_root.resolve())],
        check=True, capture_output=True, text=True, timeout=30,
    )
    qr = json.loads(run.stdout)
    sys.path.insert(0, str(args.dm_root.resolve() / "src"))
    from tiktok_dm_api.session import Session

    init_fields = [field for field in fields(Session) if field.init]
    required = {
        field.name for field in init_fields
        if field.default is MISSING and field.default_factory is MISSING
    }
    result = qr["fixtureResult"]
    supplied = {field.name: result[field.name] for field in init_fields if field.name in result}
    if result.get("cookies"):
        supplied.setdefault("cookie", "; ".join(f"{k}={v}" for k, v in result["cookies"].items()))
    if result.get("user", {}).get("id"):
        supplied.setdefault("user_id", result["user"]["id"])
    missing = sorted(required.difference(supplied))
    print("QR response fields:", ", ".join(sorted(result)))
    print("Kreatix required fields absent from the handoff:", ", ".join(missing))
    print("QR can confirm without a session:", qr["confirmedWithoutSession"])
    print("REST can fall back to device identity:", qr["deviceUsedAsFallbackUser"])
    print("REST maps failed inbox requests to an empty list:", qr["unavailableLooksEmpty"])
    # Exercise the real constructor, not just annotations, without any network.
    with patch("socket.socket.connect", side_effect=AssertionError("Network disabled")):
        try:
            Session(**supplied)
        except (TypeError, ValueError) as exc:
            print("Direct handoff rejected by the upstream constructor:", type(exc).__name__)
            return 2
    print("Constructor accepted the fixture. Live IM access is still unverified.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as exc:
        print(exc.stderr, file=sys.stderr)
        sys.exit(1)
