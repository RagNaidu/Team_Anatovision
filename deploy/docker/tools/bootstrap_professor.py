"""Create the first professor account inside the running container, without putting the password in a file, an environment variable or the shell history.

  docker compose exec -it backend python tools/bootstrap_professor.py [username]

Asks for the password twice (nothing is shown). The password rules are the app's (at least 10 characters). Refuses an existing username. Never prints the password.
"""
import getpass
import sys

sys.path.insert(0, "/app")


def main(argv):
    from src import auth
    username = argv[0] if argv else input("Username for the professor: ").strip()
    name = input("Display name (Enter = the username): ").strip() if sys.stdin.isatty() else ""
    password = getpass.getpass("Password (not shown, at least 10 characters): ")
    again = getpass.getpass("Same password again: ")
    if password != again:
        print("The two passwords are different. Nothing was created.")
        return 1
    try:
        auth.create_professor(username, password, name)
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1
    print(f"Created professor account {username}. Sign in at the site with it, then add students (Admin > Students > Import).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
