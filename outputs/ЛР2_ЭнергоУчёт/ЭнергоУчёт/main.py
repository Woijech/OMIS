import argparse
import getpass
import sys
from pathlib import Path

from energy_accounting.bootstrap import Application


def main():
    parser = argparse.ArgumentParser(description='ЭнергоУчёт · лабораторная работа 2')
    parser.add_argument('--db', type=Path, help='Файл SQLite')
    parser.add_argument('--demo', action='store_true', help='Запустить с учебными данными и аккаунтами')
    parser.add_argument('--create-admin', action='store_true', help='Создать администратора через консоль')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    path = args.db or root / 'data' / ('demo.sqlite3' if args.demo else 'energy.sqlite3')
    if args.create_admin:
        system = Application(path)
        try:
            email = input('Email администратора: ').strip()
            name = input('ФИО администратора: ').strip()
            password = getpass.getpass('Пароль (от 8 символов): ')
            if password != getpass.getpass('Повторите пароль: '):
                raise ValueError('Пароли не совпадают.')
            system.createAdmin(email, password, name)
            print('Администратор создан.')
            return 0
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 1
        finally:
            system.db.close()

    import uvicorn
    import web.app as web_app

    web_app.DEMO = args.demo
    web_app.DB = path
    web_app.DEMO_DB = path
    if args.demo:
        seed = Application(path)
        seed.seedDemo()
        seed.db.close()
    print(f'ЭнергоУчёт: http://{args.host}:{args.port}')
    uvicorn.run(web_app.app, host=args.host, port=args.port)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
