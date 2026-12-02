"""Gera os pacotes .zip para subir na Discloud.

    python tools/empacotar.py               -> _deploy/abaddon-bot.zip e _deploy/abaddon-site.zip
    python tools/empacotar.py --com-dados   -> inclui no pacote do bot uma cópia do banco local

O pacote do bot leva só o necessário para rodar: `bot/`, `main.py`, `requirements.txt` e
`discloud.config`. **Nunca** leva o `.env`: o token vai nas variáveis do painel da Discloud.
Sem `--com-dados`, a pasta `data/` também fica de fora, e por isso um novo envio não
sobrescreve o banco que já está na hospedagem.
"""

import argparse
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "_deploy"
BOT_FILES = ("main.py", "requirements.txt", "discloud.config")
SKIPPED_DIRS = {"__pycache__"}
SKIPPED_SUFFIXES = {".pyc", ".pyo"}
FORBIDDEN_NAMES = {".env"}


def iter_files(folder: Path):
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        if SKIPPED_DIRS & set(path.relative_to(folder).parts):
            continue
        if path.suffix in SKIPPED_SUFFIXES:
            continue
        yield path


def add(archive: zipfile.ZipFile, path: Path, name: str) -> None:
    if Path(name).name in FORBIDDEN_NAMES:
        raise SystemExit(f"Recusado: {name} não pode entrar no pacote.")
    archive.write(path, name)


def snapshot_database(source: Path, target: Path) -> None:
    """Cópia consistente do banco, mesmo em modo WAL e com o bot local aberto."""
    origin = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
    try:
        copy = sqlite3.connect(target)
        try:
            origin.backup(copy)
        finally:
            copy.close()
    finally:
        origin.close()


def pack_bot(with_data: bool) -> Path:
    for name in BOT_FILES:
        if not (ROOT / name).is_file():
            raise SystemExit(f"Faltou {name} na raiz do projeto.")
    target = OUTPUT / "abaddon-bot.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in BOT_FILES:
            add(archive, ROOT / name, name)
        for path in iter_files(ROOT / "bot"):
            add(archive, path, path.relative_to(ROOT).as_posix())
        if with_data:
            database = ROOT / "data" / "rpg.sqlite3"
            if not database.is_file():
                raise SystemExit("Não achei data/rpg.sqlite3 para incluir.")
            with tempfile.TemporaryDirectory() as folder:
                copy = Path(folder) / "rpg.sqlite3"
                snapshot_database(database, copy)
                add(archive, copy, "data/rpg.sqlite3")
    return target


def pack_site() -> Path | None:
    site = ROOT / "site"
    if not (site / "index.html").is_file() or not (site / "discloud.config").is_file():
        return None
    target = OUTPUT / "abaddon-site.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in iter_files(site):
            add(archive, path, path.relative_to(site).as_posix())
    return target


def describe(target: Path) -> None:
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
    print(f"{target.relative_to(ROOT).as_posix()}: {len(names)} arquivos, {target.stat().st_size // 1024} KB")


def main() -> int:
    parser = argparse.ArgumentParser(description="Gera os pacotes .zip para a Discloud.")
    parser.add_argument(
        "--com-dados",
        action="store_true",
        help="inclui uma cópia de data/rpg.sqlite3 no pacote do bot (só no primeiro envio)",
    )
    args = parser.parse_args()
    OUTPUT.mkdir(exist_ok=True)
    describe(pack_bot(args.com_dados))
    site = pack_site()
    if site is None:
        print("site/: sem index.html ou discloud.config; pacote do site não gerado.")
    else:
        describe(site)
    if args.com_dados:
        print("Atenção: este pacote do bot SUBSTITUI o banco que estiver na hospedagem.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
