"""Comandos de linha de comando.

    python -m app.cli configurar          # define usuário/senha e gera o .env
    python -m app.cli servir              # inicia o servidor em 127.0.0.1:8000
    python -m app.cli verificar [--hash]  # relatório de consistência
    python -m app.cli importar PASTA      # importa todos os arquivos de uma pasta
"""
from __future__ import annotations

import argparse
import getpass
import secrets
import sys
from pathlib import Path

from app.config import RAIZ, carregar_config


def _atualizar_env(valores: dict[str, str]) -> Path:
    env = RAIZ / ".env"
    linhas = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    restantes = dict(valores)
    saida = []
    for linha in linhas:
        chave = linha.split("=", 1)[0].strip()
        if chave in restantes:
            saida.append(f"{chave}={restantes.pop(chave)}")
        else:
            saida.append(linha)
    saida += [f"{k}={v}" for k, v in restantes.items()]
    env.write_text("\n".join(saida) + "\n", encoding="utf-8")
    return env


def configurar(args) -> None:
    from app.auth import gerar_hash_senha

    usuario = args.usuario or input("Usuário [admin]: ").strip() or "admin"
    senha = args.senha
    if not senha:
        senha = getpass.getpass("Senha: ")
        if senha != getpass.getpass("Repita a senha: "):
            sys.exit("As senhas não conferem.")
    if len(senha) < 8:
        sys.exit("Use uma senha com pelo menos 8 caracteres.")
    cfg = carregar_config()
    valores = {"BIBLIO_USUARIO": usuario, "BIBLIO_SENHA_HASH": gerar_hash_senha(senha)}
    if not cfg.chave_secreta:
        valores["BIBLIO_CHAVE_SECRETA"] = secrets.token_urlsafe(48)
    print(f"Configuração salva em {_atualizar_env(valores)}")


def servir(args) -> None:
    import uvicorn

    uvicorn.run("app.main:app_padrao", factory=True, host=args.host, port=args.porta,
                proxy_headers=True, forwarded_allow_ips="127.0.0.1", log_level="info")


def verificar(args) -> None:
    from app.contexto import Contexto

    c = Contexto.criar(carregar_config())
    r = c.verificador.executar(checar_hash=args.hash)
    print(f"Arquivos registrados: {r.total_arquivos} | Livros com arquivo: {r.total_livros_com_arquivo}")
    if r.ok:
        print("Nenhum problema encontrado.")
    for p in r.problemas:
        print(f"[{p.tipo}] {p.descricao} livro={p.livro_id or '-'} arquivo={p.arquivo_id or '-'}")
    sys.exit(0 if r.ok else 1)


def importar(args) -> None:
    from app.contexto import Contexto
    from app.servicos.biblioteca import ErroImportacao

    c = Contexto.criar(carregar_config())
    pasta = Path(args.pasta)
    arquivos = sorted(p for p in (pasta.rglob("*") if args.recursivo else pasta.iterdir()) if p.is_file())
    ok = falhas = 0
    for p in arquivos:
        try:
            r = c.biblioteca.importar(p, p.name)
            ok += 1
            print(f"OK    {p.name} -> {r.livro.titulo}")
        except ErroImportacao as e:
            falhas += 1
            print(f"ERRO  {p.name}: {e}")
    print(f"\n{ok} importados, {falhas} com erro. Os arquivos originais não foram apagados.")


def gerar_capas(args) -> None:
    """Gera capas (1ª página do PDF / capa do EPUB) para livros que ainda não têm."""
    from app.contexto import Contexto
    from app.servicos.catalogo import FiltrosLivros

    c = Contexto.criar(carregar_config())
    pagina, feitas, falhas = 1, 0, 0
    while True:
        pag = c.catalogo.listar(FiltrosLivros(ordem="titulo", direcao="asc"), pagina, 100)
        for livro in pag.itens:
            if livro.tem_capa and not args.todas:
                continue
            if c.biblioteca.gerar_capa_de_arquivos(livro):
                feitas += 1
                print(f"OK    {livro.titulo}")
            elif args.online and (img := c.metadados.buscar_capa_online(
                    livro.titulo, [a.nome for a in livro.autores], livro.isbn)):
                c.biblioteca.salvar_capa(livro.id, img)
                feitas += 1
                print(f"WEB   {livro.titulo}")
            else:
                falhas += 1
                print(f"--    {livro.titulo} (sem capa utilizável)")
        if not pag.tem_proxima:
            break
        pagina += 1
    print(f"\n{feitas} capas geradas, {falhas} livros sem capa utilizável.")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("configurar", help="define usuário e senha")
    p.add_argument("--usuario")
    p.add_argument("--senha")
    p.set_defaults(func=configurar)

    p = sub.add_parser("servir", help="inicia o servidor")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--porta", type=int, default=8000)
    p.set_defaults(func=servir)

    p = sub.add_parser("verificar", help="relatório de consistência")
    p.add_argument("--hash", action="store_true", help="também confere o sha256 (lento)")
    p.set_defaults(func=verificar)

    p = sub.add_parser("importar", help="importa os arquivos de uma pasta (sem apagá-los)")
    p.add_argument("pasta")
    p.add_argument("-r", "--recursivo", action="store_true")
    p.set_defaults(func=importar)

    p = sub.add_parser("gerar-capas", help="gera capas a partir dos arquivos dos livros")
    p.add_argument("--todas", action="store_true", help="refaz também as capas existentes")
    p.add_argument("--online", action="store_true",
                   help="se o arquivo não tiver capa, procura na Open Library / Google Books")
    p.set_defaults(func=gerar_capas)

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
