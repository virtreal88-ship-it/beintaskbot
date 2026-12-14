#!/usr/bin/env python3
"""Preview saved Operator company dates. Apply only a separately approved preview ID."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tenant_operator_company_date_backfill import run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tenant', required=True)
    parser.add_argument('--owner', type=int, required=True)
    parser.add_argument('--apply-preview', metavar='PREVIEW_ID')
    args = parser.parse_args()
    print(json.dumps(run(args.tenant, args.owner, expected_preview=args.apply_preview), indent=2))


if __name__ == '__main__':
    main()
