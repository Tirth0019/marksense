"""Add a login, change a password, remove a login, or list logins (the sign-in page uses these).

On the server, as the app user, with the env loaded:
    cd /opt/marksense
    sudo -u marksense bash -c "set -a; . /etc/marksense.env; set +a; venv/bin/python tools/set_password.py NAME"

    set_password.py NAME            # asks for the password twice (nothing shows as you type)
    set_password.py NAME --stdin    # reads the password from the first line of input (scripts)
    set_password.py NAME --remove   # takes the login away
    set_password.py --list          # login names only

Changing or removing a password signs that person out on every device straight away.
"""
import argparse
import getpass
import sys

import _path  # noqa: F401
import auth


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name", nargs="?")
    p.add_argument("--stdin", action="store_true")
    p.add_argument("--remove", action="store_true")
    p.add_argument("--list", action="store_true")
    a = p.parse_args()

    if a.list:
        print("\n".join(sorted(auth.load_users())) or "(no logins)")
        return 0
    if not a.name:
        p.error("give a login name")
    name = a.name.strip().lower()
    if a.remove:
        print(f"removed {name}" if auth.remove_user(name) else f"no login called {name}")
        return 0

    if a.stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass(f"New password for {name}: ")
        if getpass.getpass("Same again: ") != password:
            print("The two passwords don't match. Nothing changed.")
            return 1
    try:
        existed = name in auth.load_users()
        auth.set_password(name, password)
    except ValueError as e:
        print(f"{e} Nothing changed.")
        return 1
    print(f"{'changed password for' if existed else 'added login'} {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
