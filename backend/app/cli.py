"""Administration commands. Run with: python -m app.cli --help"""

import argparse
import getpass
import sys
import zipfile
from pathlib import Path

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.permissions import SUPER_ADMIN
from app.core.security import hash_password
from app.database.session import new_session
from app.models import Role, User
from app.research import imports
from app.schemas.identity import Email, FullName, NewPassword, Username
from app.services import audit_service, auth_service, user_service
from app.services.context import RequestInfo
from app.vision.models import ALL_MODELS, DEFAULT_MODEL, download


def create_admin(username: str, email: str, full_name: str, password: str) -> User:
    """Create a Super Administrator directly. This is how the first account is made."""
    user = User(
        username=TypeAdapter(Username).validate_python(username),
        email=TypeAdapter(Email).validate_python(email),
        full_name=TypeAdapter(FullName).validate_python(full_name),
    )
    TypeAdapter(NewPassword).validate_python(password)
    auth_service.check_password_strength(user, password)
    with new_session() as db:
        user_service.sync_permissions(db)
        if db.scalar(
            select(User.id).where((User.username == user.username) | (User.email == user.email))
        ):
            raise ValueError("That username or email is already in use.")
        user.role = db.scalars(select(Role).where(Role.key == SUPER_ADMIN)).one()
        user.password_hash = hash_password(password)
        db.add(user)
        db.flush()
        audit_service.record(
            db,
            "users.create",
            RequestInfo(),
            actor_label="command line",
            target=("user", user.id, user.username),
            details={"role": SUPER_ADMIN},
        )
        db.commit()
    return user


def _prepare_dataset(name: str, archive: Path | None) -> int:
    folder = get_settings().storage_dir / "datasets" / name
    try:
        if name == "simulated-movement":
            count = imports.simulated_movement(folder)
        elif archive is None:
            raise ValueError("Give the path of the downloaded zip file.")
        else:
            count = (imports.penn_fudan if name == "penn-fudan" else imports.mot15)(archive, folder)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Prepared {count} items in {folder}. Register the folder under Datasets.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="create a Super Administrator")
    admin.add_argument("--username")
    admin.add_argument("--email")
    admin.add_argument("--name")
    admin.add_argument(
        "--password-stdin", action="store_true", help="read the password from standard input"
    )
    fetch = commands.add_parser("download-model", help="download a model file")
    fetch.add_argument("name", nargs="?", default=DEFAULT_MODEL, choices=[*ALL_MODELS, "all"])
    prepare = commands.add_parser("prepare-dataset", help="convert a downloaded public dataset")
    prepare.add_argument("format", choices=["penn-fudan", "mot15", "simulated-movement"])
    prepare.add_argument("archive", nargs="?", type=Path, help="the downloaded zip file")
    args = parser.parse_args()
    if args.command == "prepare-dataset":
        return _prepare_dataset(args.format, args.archive)
    if args.command == "download-model":
        for model in ALL_MODELS.values() if args.name == "all" else [ALL_MODELS[args.name]]:
            print(f"{model.name}: {download(model, get_settings().models_dir)}")
        return 0

    username = args.username or input("Username: ")
    email = args.email or input("Email: ")
    name = args.name or input("Full name: ")
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Password (at least 12 characters): ")
        if password != getpass.getpass("Repeat password: "):
            print("The passwords do not match.", file=sys.stderr)
            return 1
    try:
        user = create_admin(username, email, name, password)
    except ValidationError as error:
        for item in error.errors():
            print(f"Not valid: {item['msg']}", file=sys.stderr)
        return 1
    except (AppError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Created Super Administrator '{user.username}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
