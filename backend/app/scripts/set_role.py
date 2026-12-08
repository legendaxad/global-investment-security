"""Set the role of an account, on the server only (there is no API for it).

    python -m app.scripts.set_role --email you@example.com --role superadmin [--replace]
    python -m app.scripts.set_role --role user          # demote the superadmin

The same as `python -m app.scripts.admin promote|demote` (scripts/admin.sh).
"""

import argparse
import sys

from app.scripts import admin


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.scripts.set_role", description=__doc__.split("\n")[0])
    parser.add_argument("--email")
    parser.add_argument("--role", choices=["superadmin", "admin", "user"], required=True)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args(argv)
    if args.role in ("superadmin", "admin"):
        if not args.email:
            parser.error("--email is required for --role superadmin")
        return admin.main(["promote", "--email", args.email, *(["--replace"] if args.replace else [])])
    return admin.main(["demote"])


if __name__ == "__main__":
    sys.exit(main())
