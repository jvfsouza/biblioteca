"""Capas geradas a partir da primeira página do PDF."""
from __future__ import annotations

from PIL import Image, ImageDraw

from app.servicos.metadados import MetadadosService
from tests.conftest import fazer_pdf


def _pdf_com_desenho(destino):
    destino.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (400, 600), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, 360, 300], fill=(120, 30, 30))
    img.save(destino, "PDF")
    return destino


def test_capa_pdf_gera_jpeg(tmp_path):
    dados = MetadadosService.capa_pdf(_pdf_com_desenho(tmp_path / "x.pdf"))
    assert dados and dados[:3] == b"\xff\xd8\xff"


def test_pagina_em_branco_nao_vira_capa(tmp_path):
    assert MetadadosService.capa_pdf(fazer_pdf(tmp_path / "branco.pdf")) is None


def test_pdf_invalido_nao_quebra(tmp_path):
    p = tmp_path / "ruim.pdf"
    p.write_bytes(b"%PDF-1.4 lixo")
    assert MetadadosService.capa_pdf(p) is None


def test_importar_pdf_salva_capa(c, tmp_path, cliente):
    p = _pdf_com_desenho(tmp_path / "f" / "Titulo (Autor).pdf")
    livro = c.biblioteca.importar(p, p.name).livro
    assert livro.tem_capa
    r = cliente.get(f"/livros/{livro.id}/capa")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"


def test_adicionar_formato_gera_capa_se_faltava(c, tmp_path):
    from app.servicos.catalogo import DadosLivro
    livro = c.biblioteca.criar_sem_arquivo(DadosLivro(titulo="Sem capa"))
    assert not livro.tem_capa
    p = _pdf_com_desenho(tmp_path / "f" / "a.pdf")
    livro = c.biblioteca.importar(p, p.name, livro_id=livro.id).livro
    assert livro.tem_capa


def test_gerar_capa_de_arquivos_para_livro_existente(c, tmp_path):
    p = _pdf_com_desenho(tmp_path / "f" / "b.pdf")
    livro = c.biblioteca.importar(p, p.name).livro
    c.biblioteca.caminho_capa(livro.id).unlink()
    c.catalogo.definir_capa(livro.id, False)
    assert c.biblioteca.gerar_capa_de_arquivos(c.catalogo.obter(livro.id))
    assert c.catalogo.obter(livro.id).tem_capa
