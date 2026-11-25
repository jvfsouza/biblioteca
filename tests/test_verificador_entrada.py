from app.bancos.arquivos import Arquivo
from tests.conftest import dados, fazer_epub, fazer_invalido, fazer_pdf


def _tipos(rel):
    return sorted(p.tipo for p in rel.problemas)


def test_verificador(c, arquivos_dir):
    r = c.biblioteca.importar(fazer_pdf(arquivos_dir / "a.pdf"), "a.pdf")
    c.biblioteca.importar(fazer_epub(arquivos_dir / "b.epub"), "b.epub")
    rel = c.verificador.executar(checar_hash=True)
    assert rel.ok and rel.total_arquivos == 2 and rel.total_livros_com_arquivo == 2

    caminho = c.arquivos.caminho(r.arquivo)
    original = caminho.read_bytes()
    caminho.write_bytes(original + b"lixo")
    assert c.verificador.executar().ok  # sem checar_hash não percebe
    rel = c.verificador.executar(checar_hash=True)
    assert _tipos(rel) == ["arquivo_corrompido"] and rel.problemas[0].arquivo_id == r.arquivo.id

    caminho.unlink()
    rel = c.verificador.executar(checar_hash=True)
    assert _tipos(rel) == ["arquivo_ausente"]
    caminho.write_bytes(original)
    assert c.verificador.executar(checar_hash=True).ok


def test_verificador_orfao_e_sem_arquivo(c, arquivos_dir):
    with c.bancos.sessao_arquivos() as s:
        s.add(Arquivo(id="orf", localizacao_id="loc-orfa", storage_key="xx/orf.pdf", formato="pdf",
                      nome_original=None, tamanho_bytes=1, sha256="0" * 64))
        s.commit()
    livro = c.catalogo.criar(dados("Fantasma"), localizacao_id="loc-inexistente", formatos=["pdf"])
    rel = c.verificador.executar()
    tipos = _tipos(rel)
    assert "arquivo_orfao" in tipos
    assert "arquivo_ausente" in tipos  # xx/orf.pdf não existe
    sem = [p for p in rel.problemas if p.tipo == "livro_sem_arquivo"]
    assert [p.livro_id for p in sem] == [livro.id]


def test_verificador_nao_registrado_e_sem_ativo(c, arquivos_dir):
    r = c.biblioteca.importar(fazer_pdf(arquivos_dir / "a.pdf"), "a.pdf")
    perdido = c.config.livros_dir / "zz" / "perdido.pdf"
    perdido.parent.mkdir(parents=True)
    perdido.write_bytes(b"%PDF-")
    (c.config.livros_dir / "zz" / "x.pdf.parcial").write_bytes(b"ignorado")
    rel = c.verificador.executar()
    assert _tipos(rel) == ["arquivo_nao_registrado"]
    assert "zz/perdido.pdf" in rel.problemas[0].descricao
    perdido.unlink()

    c.biblioteca.excluir_arquivo(r.arquivo.id)
    assert _tipos(c.verificador.executar()) == ["livro_sem_arquivo_ativo"]
    c.biblioteca.restaurar_arquivo(r.arquivo.id)
    c.biblioteca.excluir_livro(r.livro.id)
    assert c.verificador.executar().ok  # livro e arquivos na lixeira: consistente


# ---------------- pasta de entrada ----------------
def test_varrer_espera_estabilidade(c):
    p = fazer_pdf(c.config.entrada_dir / "Autora - Obra.pdf", titulo=None, autor=None)
    (c.config.entrada_dir / "baixando.part").write_bytes(b"x")
    (c.config.entrada_dir / ".oculto.pdf").write_bytes(b"x")
    assert c.entrada.varrer() == []
    assert p.exists()
    res = c.entrada.varrer()
    assert len(res) == 1 and res[0]["ok"] and res[0]["titulo"] == "Obra"
    assert not p.exists()
    livro = c.catalogo.obter(res[0]["livro_id"])
    assert [a.nome for a in livro.autores] == ["Autora"]
    assert (c.config.entrada_dir / "baixando.part").exists()


def test_varrer_arquivo_mudando_nao_importa(c):
    p = fazer_pdf(c.config.entrada_dir / "a.pdf")
    c.entrada.varrer()
    with open(p, "ab") as f:
        f.write(b"\n% mais bytes\n")
    assert c.entrada.varrer() == []  # tamanho mudou: espera mais uma varredura
    assert len(c.entrada.varrer()) == 1


def test_varrer_invalido_e_duplicado_vao_para_erros(c, arquivos_dir):
    orig = fazer_pdf(arquivos_dir / "a.pdf")
    c.biblioteca.importar(orig, "a.pdf")
    (c.config.entrada_dir / "dup.pdf").write_bytes(orig.read_bytes())
    fazer_invalido(c.config.entrada_dir / "falso.pdf")
    res = c.entrada.varrer(forcar=True)
    assert sorted((r["arquivo"], r["ok"]) for r in res) == [("dup.pdf", False), ("falso.pdf", False)]
    erros = c.config.entrada_dir / "erros"
    for nome in ("dup.pdf", "falso.pdf"):
        assert (erros / nome).is_file()
        assert (erros / f"{nome}.log").is_file()
        assert not (c.config.entrada_dir / nome).exists()
    assert "já está cadastrado" in (erros / "dup.pdf.log").read_text(encoding="utf-8")
    assert "não suportado" in (erros / "falso.pdf.log").read_text(encoding="utf-8")
    # mesmo nome de novo: não sobrescreve o anterior
    fazer_invalido(c.config.entrada_dir / "falso.pdf")
    c.entrada.varrer(forcar=True)
    assert len([p for p in erros.iterdir() if p.name.startswith("falso") and p.suffix == ".pdf"]) == 2
