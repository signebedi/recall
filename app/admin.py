"""Admin CLI for one-time registration access codes.

Setting up a new passkey requires a code generated here, so only people the
admin has invited can register. Codes are six characters, single use, and can
be disabled at any point before they are redeemed.

Usage (from the project root, with DB_PATH/.env exported as for run.sh):

    python -m app.admin create          # generate and print a new code
    python -m app.admin disable CODE    # make an unused code unredeemable
    python -m app.admin list            # show every code and its status
"""

from __future__ import annotations

import argparse
import sys
import time

from . import db


def _fmt_time(ts) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else ""


def _status(row) -> str:
    if row["used_at"]:
        return "used"
    if row["disabled_at"]:
        return "disabled"
    return "unused"


def cmd_create() -> int:
    code = db.create_access_code()
    print(code)
    print("Give this code to the person you are inviting. It works one time.")
    return 0


def cmd_disable(code: str) -> int:
    code = code.strip().upper()
    if db.disable_access_code(code):
        print(f"Code {code} is disabled. It can no longer be used.")
        return 0
    row = db.get_access_code(code)
    if row is None:
        print(f"No code {code} exists.", file=sys.stderr)
    elif row["used_at"]:
        print(f"Code {code} was already used; there is nothing to disable.", file=sys.stderr)
    else:
        print(f"Code {code} is already disabled.", file=sys.stderr)
    return 1


def cmd_list() -> int:
    rows = db.list_access_codes()
    if not rows:
        print("No access codes yet. Create one with: python -m app.admin create")
        return 0
    print(f"{'CODE':<8} {'STATUS':<10} {'CREATED':<17} {'USED':<17}")
    for row in rows:
        print(
            f"{row['code']:<8} {_status(row):<10} "
            f"{_fmt_time(row['created_at']):<17} {_fmt_time(row['used_at']):<17}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.admin", description="Manage registration access codes."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create", help="generate and print a new one-time code")
    disable = sub.add_parser("disable", help="make an unused code unredeemable")
    disable.add_argument("code", help="the six character code to disable")
    sub.add_parser("list", help="show every code and its status")

    args = parser.parse_args(argv)
    db.init_db()
    if args.command == "create":
        return cmd_create()
    if args.command == "disable":
        return cmd_disable(args.code)
    return cmd_list()


if __name__ == "__main__":
    sys.exit(main())
