"""Busca de metadados: APIs públicas (por ISBN) e dados embutidos nos arquivos."""
from __future__ import annotations

import logging
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from app.util import limpar_isbn

log = logging.getLogger(__name__)

USER_AGENT = "BibliotecaPessoal/1.0 (self-hosted)"


@dataclass
class Metadados:
    titulo: str | None = None
    subtitulo: str | None = None
    autores: list[str] = field(default_factory=list)
    categorias: list[str] = field(default_factory=list)
    isbn: str | None = None
    ano: int | None = None
    editora: str | None = None
    idioma: str | None = None
    sinopse: str | None = None
    capa_url: str | None = None
    capa_bytes: bytes | None = None
    fonte: str | None = None

    def completar_com(self, outro: "Metadados") -> "Metadados":
        """Preenche campos vazios com os de `outro`."""
        for nome in ("titulo", "subtitulo", "isbn", "ano", "editora", "idioma",
                     "sinopse", "capa_url", "capa_bytes"):
            if not getattr(self, nome) and getattr(outro, nome):
                setattr(self, nome, getattr(outro, nome))
        if not self.autores:
            self.autores = list(outro.autores)
        if not self.categorias:
            self.categorias = list(outro.categorias)
        return self


_LIXO = re.compile(
    r"^\s*(z-?lib|1lib|vertopal|calibre|untitled|unknown|desconhecido|sem t[ií]tulo|"
    r"microsoft word|documento\d*\b|www\.|https?://)", re.I)


def titulo_lixo(texto: str | None) -> bool:
    """Títulos/autores gerados por sites e conversores, que não descrevem o livro."""
    return bool(texto) and bool(_LIXO.search(texto) or re.search(r"\.(com|org|sk|net)\b", texto, re.I))


def _ano(texto: str | None) -> int | None:
    if not texto:
        return None
    m = re.search(r"(1[0-9]{3}|20[0-9]{2})", str(texto))
    return int(m.group(1)) if m else None


_IDIOMAS_OL = {"por": "pt", "eng": "en", "spa": "es", "fre": "fr", "ger": "de", "ita": "it",
               "jpn": "ja", "rus": "ru", "chi": "zh", "lat": "la"}


def _idioma(cod: str | None) -> str | None:
    if not cod:
        return None
    cod = cod.strip().lower().replace("_", "-")
    if len(cod) == 3:
        return _IDIOMAS_OL.get(cod, cod)
    return cod.split("-")[0][:20] or None


class MetadadosService:
    def __init__(self, online: bool = True, timeout: float = 10.0):
        self.online = online
        self.timeout = timeout

    # ---------- ISBN ----------
    def por_isbn(self, isbn: str) -> Metadados | None:
        isbn = limpar_isbn(isbn)
        if not isbn or not self.online:
            return None
        for fonte in (self._open_library, self._google_books):
            try:
                m = fonte(isbn)
                if m and m.titulo:
                    m.isbn = m.isbn or isbn
                    return m
            except Exception as e:  # rede, JSON inválido etc.
                log.warning("Falha ao consultar %s para ISBN %s: %s", fonte.__name__, isbn, e)
        return None

    def _get(self, url: str, **params) -> httpx.Response:
        return httpx.get(url, params=params, timeout=self.timeout,
                         headers={"User-Agent": USER_AGENT}, follow_redirects=True)

    def _open_library(self, isbn: str) -> Metadados | None:
        r = self._get("https://openlibrary.org/api/books",
                      bibkeys=f"ISBN:{isbn}", format="json", jscmd="data")
        r.raise_for_status()
        d = r.json().get(f"ISBN:{isbn}")
        if not d:
            return None
        sinopse = None
        try:
            r2 = self._get(f"https://openlibrary.org/isbn/{isbn}.json")
            if r2.status_code == 200:
                ed = r2.json()
                desc = ed.get("description")
                sinopse = desc.get("value") if isinstance(desc, dict) else desc
                langs = ed.get("languages") or []
                idioma = _idioma(langs[0]["key"].rsplit("/", 1)[-1]) if langs else None
            else:
                idioma = None
        except Exception:
            idioma = None
        return Metadados(
            titulo=d.get("title"),
            subtitulo=d.get("subtitle"),
            autores=[a["name"] for a in d.get("authors", []) if a.get("name")],
            categorias=[s["name"] for s in d.get("subjects", [])[:5] if s.get("name")],
            ano=_ano(d.get("publish_date")),
            editora=(d.get("publishers") or [{}])[0].get("name"),
            idioma=idioma,
            sinopse=sinopse,
            capa_url=(d.get("cover") or {}).get("large") or (d.get("cover") or {}).get("medium"),
            fonte="Open Library",
        )

    def _google_books(self, isbn: str) -> Metadados | None:
        r = self._get("https://www.googleapis.com/books/v1/volumes", q=f"isbn:{isbn}")
        r.raise_for_status()
        itens = r.json().get("items") or []
        if not itens:
            return None
        v = itens[0].get("volumeInfo", {})
        capas = v.get("imageLinks") or {}
        capa = capas.get("thumbnail") or capas.get("smallThumbnail")
        return Metadados(
            titulo=v.get("title"),
            subtitulo=v.get("subtitle"),
            autores=v.get("authors") or [],
            categorias=v.get("categories") or [],
            ano=_ano(v.get("publishedDate")),
            editora=v.get("publisher"),
            idioma=_idioma(v.get("language")),
            sinopse=v.get("description"),
            capa_url=capa.replace("http://", "https://") if capa else None,
            fonte="Google Books",
        )

    def buscar_capa_online(self, titulo: str, autores: list[str], isbn: str | None = None) -> bytes | None:
        """Procura a capa pelo ISBN ou por título + autor (Open Library e Google Books)."""
        if not self.online:
            return None
        if isbn:
            m = self.por_isbn(isbn)
            if m and m.capa_url and (img := self.baixar_capa(m.capa_url)):
                return img
        from app.util import normalizar
        limpo = re.sub(r"^\s*\d+\s*-\s*", "", titulo)              # "22308 - MITOLOGIAS"
        limpo = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", limpo).strip()  # "(editora 34)"
        titulo_curto = re.split(r"\s[:\-–]\s|:", limpo)[0].strip() or limpo
        variantes = [titulo_curto]
        palavras = titulo_curto.split()
        if len(palavras) > 4:  # títulos longos: tenta também só o começo
            variantes.append(" ".join(palavras[:4]))
        for t in variantes:
            for autor in ([autores[0]] if autores else []) + [None]:
                img = self._buscar_capa(t, autor)
                if img:
                    return img
        # último recurso: duas primeiras palavras, só com autor (evita capa de outro livro)
        if len(palavras) > 2 and autores:
            return self._buscar_capa(" ".join(palavras[:2]), autores[0])
        return None

    def _buscar_capa(self, titulo_curto: str, autor: str | None) -> bytes | None:
        from app.util import normalizar
        alvo = set(normalizar(titulo_curto).split())

        def parecido(t: str | None) -> bool:
            if not t:
                return False
            palavras = set(normalizar(t).split())
            if not alvo or not palavras:
                return False
            # o título encontrado cobre o nosso, ou o nosso contém o encontrado inteiro
            return (len(alvo & palavras) / len(alvo) >= 0.6
                    or (len(palavras) >= 2 and palavras <= alvo))

        try:  # Open Library
            params = {"title": titulo_curto, "limit": 5, "fields": "title,cover_i"}
            if autor:
                params["author"] = autor
            for doc in self._get("https://openlibrary.org/search.json", **params).json().get("docs", []):
                if doc.get("cover_i") and parecido(doc.get("title")):
                    img = self.baixar_capa(f"https://covers.openlibrary.org/b/id/{doc['cover_i']}-L.jpg")
                    if img:
                        return img
        except Exception as e:
            log.warning("Open Library falhou para %r: %s", titulo, e)
        try:  # Google Books
            q = f'intitle:"{titulo_curto}"' + (f' inauthor:"{autor}"' if autor else "")
            for item in self._get("https://www.googleapis.com/books/v1/volumes", q=q, maxResults=5).json().get("items", []):
                v = item.get("volumeInfo", {})
                links = v.get("imageLinks") or {}
                url = links.get("thumbnail") or links.get("smallThumbnail")
                if url and parecido(v.get("title")):
                    url = url.replace("http://", "https://").replace("&edge=curl", "").replace("zoom=1", "zoom=2")
                    img = self.baixar_capa(url)
                    if img:
                        return img
        except Exception as e:
            log.warning("Google Books falhou para %r: %s", titulo, e)
        return None

    def baixar_capa(self, url: str) -> bytes | None:
        if not self.online or not url:
            return None
        try:
            r = self._get(url)
            tipo = r.headers.get("content-type", "")
            # Open Library devolve um GIF 1x1 quando não há capa.
            if r.status_code == 200 and tipo.startswith("image/") and len(r.content) > 1000:
                return r.content
        except Exception as e:
            log.warning("Falha ao baixar capa %s: %s", url, e)
        return None

    # ---------- arquivo ----------
    def do_arquivo(self, caminho: Path, formato: str, nome_original: str) -> Metadados:
        m = Metadados(fonte="arquivo")
        try:
            if formato == "epub":
                m = self._epub(caminho)
            elif formato == "pdf":
                m = self._pdf(caminho)
            elif formato in ("mobi", "azw3"):
                m = self._mobi(caminho)
        except Exception as e:
            log.warning("Não foi possível ler metadados de %s: %s", nome_original, e)
        pelo_nome = self.do_nome(nome_original)
        if titulo_lixo(m.titulo):
            m.titulo = None
        m.autores = [a for a in m.autores if not titulo_lixo(a)]
        # Em PDF o título/autor embutido costuma ser lixo ("Microsoft Word - ..."); quando o
        # nome do arquivo segue o padrão "Título (Autor)", ele é mais confiável.
        if formato == "pdf" and pelo_nome.autores and pelo_nome.titulo:
            m.titulo, m.autores = pelo_nome.titulo, pelo_nome.autores
        return m.completar_com(pelo_nome)

    @staticmethod
    def do_nome(nome_original: str) -> Metadados:
        """Usa o nome do arquivo. Aceita 'Título (Autor, Autor)', 'Autor - Título' ou só 'Título'.
        Remove sufixos de sites como '(z-library.sk, 1lib.sk, z-lib.sk)'."""
        base = Path(nome_original).stem
        base = re.sub(r"\s*\(\d+\)\s*$", "", base)  # "(1)" de cópias baixadas de novo
        base = re.sub(r"\s*\((?:[\w.-]*z-?lib[\w.-]*|1lib[\w.]*)(?:,\s*[\w.-]+)*\)\s*$", "", base, flags=re.I)
        base = re.sub(r"\s*\(\d+\)\s*$", "", base)
        # variante com hífens: "Titulo-Do-Livro-_Autor-Um_-Autor-Dois_-_z-library.sk_..."
        hif = re.match(r"^(.+?)-_(.+?)_?-_(?:z-?lib|1lib).*$", base, re.I)
        if hif:
            titulo = re.sub(r"_?-", " ", hif.group(1)).replace("_", " ").strip()
            autores = [a.replace("-", " ").strip(" _") for a in re.split(r"_-", hif.group(2))]
            return Metadados(titulo=re.sub(r"\s+", " ", titulo),
                             autores=[a for a in autores if a], fonte="nome do arquivo")
        base = re.sub(r"[_]+", " ", base).strip()
        m = re.fullmatch(r"(.+?)\s*\(([^()]+)\)", base)
        if m and not re.fullmatch(r"\d+", m.group(2).strip()):
            autores = [re.sub(r"\s+etc\.?$", "", a.strip(), flags=re.I)
                       for a in re.split(r",|;|\s{2,}|&", m.group(2))]
            autores = [a for a in autores if a and a.lower() not in ("etc", "etc.")]
            return Metadados(titulo=m.group(1).strip(), autores=autores, fonte="nome do arquivo")
        if " - " in base:
            autor, titulo = base.split(" - ", 1)
            return Metadados(titulo=titulo.strip(), autores=[autor.strip()], fonte="nome do arquivo")
        return Metadados(titulo=base or None, fonte="nome do arquivo")

    def _epub(self, caminho: Path) -> Metadados:
        import ebooklib
        from ebooklib import epub

        livro = epub.read_epub(str(caminho), options={"ignore_ncx": True})

        def dc(nome: str) -> list[str]:
            return [v[0] for v in livro.get_metadata("DC", nome) if v and v[0]]

        isbn = next((limpar_isbn(i) for i in dc("identifier") if limpar_isbn(i)), None)
        capa = None
        for item in livro.get_items_of_type(ebooklib.ITEM_COVER):
            capa = item.get_content()
            break
        if capa is None:
            for item in livro.get_items_of_type(ebooklib.ITEM_IMAGE):
                if "cover" in (item.get_name() or "").lower():
                    capa = item.get_content()
                    break
        sinopse = (dc("description") or [None])[0]
        if sinopse:
            sinopse = re.sub(r"<[^>]+>", "", sinopse).strip()
        return Metadados(
            titulo=(dc("title") or [None])[0],
            autores=dc("creator"),
            categorias=dc("subject")[:5],
            isbn=isbn,
            ano=_ano((dc("date") or [None])[0]),
            editora=(dc("publisher") or [None])[0],
            idioma=_idioma((dc("language") or [None])[0]),
            sinopse=sinopse,
            capa_bytes=capa,
            fonte="EPUB",
        )

    @staticmethod
    def capa_pdf(caminho: Path, largura: int = 600) -> bytes | None:
        """Renderiza a primeira página do PDF como JPEG (usada como capa)."""
        try:
            import io

            import pypdfium2 as pdfium

            doc = pdfium.PdfDocument(str(caminho))
            try:
                if len(doc) == 0:
                    return None
                pagina = doc[0]
                w, _ = pagina.get_size()
                img = pagina.render(scale=max(0.2, min(4.0, largura / (w or largura)))).to_pil()
                pagina.close()
            finally:
                doc.close()
            img = img.convert("RGB")
            # página praticamente em branco não serve de capa
            if img.convert("L").getextrema()[0] > 245:
                return None
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=82, optimize=True, progressive=True)
            return buf.getvalue()
        except Exception as e:
            log.warning("Falha ao gerar capa do PDF %s: %s", caminho, e)
            return None

    def _pdf(self, caminho: Path) -> Metadados:
        from pypdf import PdfReader

        capa = self.capa_pdf(caminho)
        info = PdfReader(str(caminho)).metadata or {}
        titulo = (info.get("/Title") or "").strip() or None
        autor = (info.get("/Author") or "").strip()
        # títulos genéricos gerados por editores de texto não servem
        if titulo and re.fullmatch(r"(untitled|sem t[ií]tulo|microsoft word.*|documento\d*)", titulo, re.I):
            titulo = None
        autores = [a.strip() for a in re.split(r";|&| and | e ", autor) if a.strip()] if autor else []
        return Metadados(titulo=titulo, autores=autores, capa_bytes=capa, fonte="PDF")

    def _mobi(self, caminho: Path) -> Metadados:
        """Lê o cabeçalho EXTH do MOBI/AZW3 (título, autor, editora, ISBN)."""
        dados = caminho.read_bytes()[:200_000]
        rec0 = struct.unpack(">I", dados[78:82])[0]
        mobi = dados[rec0:]
        if mobi[16:20] != b"MOBI":
            return Metadados(fonte="MOBI")
        tam_cab = struct.unpack(">I", mobi[20:24])[0]
        nome_off, nome_len = struct.unpack(">II", mobi[84:92])
        titulo = mobi[nome_off:nome_off + nome_len].decode("utf-8", "replace") or None
        m = Metadados(titulo=titulo, fonte="MOBI")
        flags = struct.unpack(">I", mobi[128:132])[0]
        if flags & 0x40:
            exth = mobi[16 + tam_cab:]
            if exth[:4] == b"EXTH":
                qtd = struct.unpack(">I", exth[8:12])[0]
                pos = 12
                for _ in range(qtd):
                    tipo, tam = struct.unpack(">II", exth[pos:pos + 8])
                    valor = exth[pos + 8:pos + tam].decode("utf-8", "replace").strip()
                    pos += tam
                    if tipo == 100 and valor:
                        m.autores.append(valor)
                    elif tipo == 101:
                        m.editora = valor or None
                    elif tipo == 103:
                        m.sinopse = re.sub(r"<[^>]+>", "", valor) or None
                    elif tipo == 104:
                        m.isbn = limpar_isbn(valor)
                    elif tipo == 105 and valor:
                        m.categorias.append(valor)
                    elif tipo == 106:
                        m.ano = _ano(valor)
                    elif tipo == 503 and valor:
                        m.titulo = valor
                    elif tipo == 524:
                        m.idioma = _idioma(valor)
        return m
