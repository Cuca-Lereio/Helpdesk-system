"""Create the first administrator without committing credentials."""
from getpass import getpass
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from pydantic import ValidationError

from .db import database, User
from .schemas import UserCreate
from .security import hash_password


def main():
    engine, sessions = database()
    try:
        with sessions() as db:
            if db.scalar(select(User.id).where(User.role == "admin")) is not None:
                print("Já existe um administrador. Use o painel para criar outras contas.")
                return
            try:
                username = input("Usuário: ")
                name = input("Nome: ")
                password = getpass("Senha (mínimo de 12 caracteres): ")
                if password != getpass("Confirme a senha: "):
                    raise SystemExit("As senhas não coincidem.")
                data = UserCreate(username=username, name=name, department="TI", role="admin", password=password)
            except ValidationError:
                raise SystemExit("Dados inválidos. Verifique usuário, nome e senha.") from None
            db.add(User(username=data.username.lower(), name=data.name, department=data.department,
                        role=data.role, password_hash=hash_password(data.password)))
            try:
                db.commit()
            except IntegrityError:
                raise SystemExit("Não foi possível criar a conta.") from None
            print("Administrador criado.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
