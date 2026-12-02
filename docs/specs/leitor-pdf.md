# Spec — Leitor de PDF e EPUB no navegador

## Problema
No tablet e em outros dispositivos o PDF só pode ser baixado. O usuário quer um botão **"Ler"** ao lado de
"Download" que abra o livro numa **nova aba**, pronto para leitura, sem baixar o arquivo.

## Decisões
| Tema | Decisão | Motivo |
|---|---|---|
| Motor | **PDF.js (Mozilla), viewer genérico pré-compilado**, vendorizado em `app/static/pdfjs/` (sem CDN) | Funciona igual em iPad/Android/desktop; renderiza página a página; já traz zoom, busca, miniaturas, modo escuro do sistema e **lembra a última página** (localStorage) |
| Versão | Última release estável `pdfjs-*-dist.zip` de github.com/mozilla/pdf.js/releases (build "modern"). Registrar a versão em `app/static/pdfjs/VERSAO.txt` | Reprodutível |
| Escopo | `pdf` (PDF.js) e `epub` (epub.js, ver "Fase 2"). MOBI/AZW3 ficam fora (botão não aparece, rotas 404) | Pedido do usuário |
| Segurança | Sem endurecimento extra (biblioteca de uso pessoal). Manter `isEvalSupported=false` (padrão do PDF.js) | Decisão do usuário |

## Backend (`app/main.py`)
1. Nova rota `GET /arquivos/{arquivo_id}/conteudo`:
   - Mesma lógica de `download` (404/410 iguais), mas `Content-Disposition: inline` e `media_type="application/pdf"`.
   - Só para `arq.formato == "pdf"`, senão 404.
   - `Cache-Control: private, max-age=3600`.
   - Deve responder `Range` → `206 Partial Content` + `Accept-Ranges: bytes` (o `FileResponse` do Starlette 1.10 já faz; **cobrir com teste**).
   - Exige sessão (já garantido pelo middleware; não abrir exceção).
2. Nova rota `GET /arquivos/{arquivo_id}/ler`: redireciona (302) para
   `/static/pdfjs/web/viewer.html?file=/arquivos/{id}/conteudo#…` ou renderiza um template fino. Para não-PDF → 404.
   O título da aba deve ser o título do livro (PDF.js usa o título do PDF; aceitável, mas preferir o do livro se simples).
3. **Rate limit** (`_verificar_taxa`): o PDF.js faz dezenas de requisições `Range`. Isentar `/arquivos/*/conteudo`
   e `/static/pdfjs/*` do limitador de download **e** do geral (continuam autenticados). Não mexer no limite de `/download`.
4. `/static/pdfjs/**` precisa exigir sessão? Os arquivos do viewer são públicos (código aberto) — tudo bem seguir a regra
   atual de `/static`. O conteúdo do livro (`/conteudo`) é que exige sessão.
5. Cabeçalhos globais: `X-Frame-Options: DENY` não atrapalha (viewer não usa iframe). Verificar que nenhum cabeçalho
   global (ex.: CSP, se existir) bloqueia o worker `pdf.worker.mjs` ou `blob:`.

## Configuração do PDF.js
- `rangeChunkSize` = 1 MiB (padrão 64 KiB geraria ~1600 requisições para 100 MB).
- `disableAutoFetch = true` e `disableStream = true`: baixa só as páginas visitadas → abre rápido em arquivos grandes.
- Aplicar via `AppOptions` sem editar os arquivos vendorizados se possível (ex.: script próprio
  `app/static/pdfjs-config.js` ouvindo `webviewerloaded`); se não der, um patch mínimo documentado em `VERSAO.txt`.
- Idioma da interface: `pt-BR` (o viewer já traz `locale/pt-BR`).
- Remover do pacote vendorizado o que não for usado em produção (`*.map`, exemplo `compressed.tracemonkey-pldi-09.pdf`) para não inchar o repo.

## Frontend (`app/templates/livro.html`)
- Para cada arquivo com `a.formato == "pdf"`, botão `<a class="btn" href="/arquivos/{{ a.id }}/ler" target="_blank" rel="noopener">Ler</a>`
  **antes** de "Download". Estilo consistente com `style.css`.
- API (`app/api.py`): adicionar `ler_url` no JSON do arquivo quando for PDF (opcional, barato).

## Testes (`tests/`)
- `/conteudo` sem sessão → redireciona/401 como o download.
- `/conteudo` de PDF → 200, `content-type: application/pdf`, `content-disposition` começa com `inline`.
- `/conteudo` com `Range: bytes=0-99` → 206, 100 bytes, `content-range` correto.
- `/conteudo` e `/ler` de MOBI → 404 (EPUB: ver Fase 2). Arquivo inexistente → 404.
- `/ler` de PDF → redireciona para o viewer com `file=` correto.
- Rate limit: 100 requisições seguidas a `/conteudo` não retornam 429; `/download` continua limitado.
- `livro.html` mostra "Ler" para PDF e EPUB, nunca para itens na lixeira (testes da Fase 2 em `tests/test_leitor.py`).
- `pytest` inteiro verde.

## Verificação manual (feita pelo agente)
Subir o servidor (`.claude/launch.json` → `biblioteca`), logar, abrir um livro PDF, clicar "Ler", confirmar que
renderiza, navega páginas e que as requisições a `/conteudo` são `206`. Screenshot como prova.
Testar em viewport `tablet` (768×1024).

## Fase 2 — lixeira, progresso sincronizado e EPUB

### Lixeira
- `/conteudo`, `/ler` e `/progresso` respondem **404** se o arquivo estiver excluído **ou** o livro estiver na
  lixeira (`Biblioteca.arquivo_para_download` já aplica as duas regras; o helper `_arquivo_leitura` em
  `main.py` acrescenta o filtro de formato). `/download` não mudou.
- O botão "Ler" (`livro.html`) e o `ler_url` da API só aparecem para `pdf`/`epub` não excluídos.

### Progresso de leitura (servidor é a fonte da verdade)
- Tabela `progresso_leitura` no **`arquivos.db`** (`arquivo_id` PK, `posicao` texto ≤ 500, `atualizado_em`).
  É dado por arquivo físico (a posição depende do formato), sem nada do catálogo. Criada pelo
  `create_all` já existente em `Bancos`, que cria tabelas novas em bancos antigos sem migração.
- `GET /arquivos/{id}/progresso` → `{"posicao": str|null, "atualizado_em": iso|null}`, `Cache-Control: no-store`.
- `PUT` (ou `POST`) `/arquivos/{id}/progresso` com `{"posicao": "..."}`: texto de 1 a 500 caracteres
  (422 senão; 400 JSON inválido). Posição = número da página (PDF) ou CFI (EPUB).
- **CSRF:** o projeto não tem token; a proteção é o cookie `SameSite=Lax`. Além disso a rota exige
  `Content-Type: application/json` (415 senão) — um formulário de outro site não consegue enviar isso sem
  preflight CORS. Por isso o cliente usa `fetch(..., {keepalive: true})` e **não** `sendBeacon`.
- Exige sessão (middleware). Isenta do rate limit pela mesma regex estrita de `/conteudo`:
  `fullmatch(r"/arquivos/[^/]+/(?:conteudo|progresso)")`.
- Cliente compartilhado `app/static/leitor-progresso.js` (`ProgressoLeitura(id)`): `carregar()`,
  `salvar(pos)` com debounce de 1,5 s, e envio imediato (keepalive) em `visibilitychange→hidden` e `pagehide`.
- PDF: `/ler` passa `&arquivo={id}` ao viewer. `pdfjs-config.js` carrega `leitor-progresso.js`
  (via `document.write`, sem novo patch no viewer), busca o progresso **antes** de `app.open` e embrulha
  `setInitialView` para abrir na página do servidor, sobrepondo a memória local do PDF.js
  (um `#page=` explícito na URL ainda vence). Salva em `pagechanging`.

### EPUB
- Motor: **epub.js 0.3.93** + **JSZip 3.10.2** (`dist/*.min.js` do npm), vendorizados em
  `app/static/epubjs/` (versões e sha256 em `VERSAO.txt`, sem patches).
- `/conteudo` serve EPUB com `application/epub+zip`, `inline` (Range continua funcionando).
- `/ler` de EPUB renderiza `app/templates/leitor_epub.html` (página própria, **sem** `base.html`, para usar a
  tela inteira no tablet): título, área de leitura, anterior/próximo, swipe, setas ←/→, sumário (TOC),
  A-/A+, tema claro/escuro (preferências de exibição em `localStorage`, por dispositivo) e indicador de
  progresso (% do livro após `locations.generate`, antes disso página do capítulo). O livro é baixado
  inteiro como `ArrayBuffer` (a URL não termina em `.epub`). Progresso via CFI com a mesma API.
- Cabeçalhos globais: `X-Frame-Options: DENY` vale só para respostas HTTP carregadas *em* frames. O epub.js
  renderiza capítulos em iframes `srcdoc`/blob criados pela própria página (não são respostas do servidor),
  então o cabeçalho não interfere e **não foi alterado**. Não há CSP global. O iframe do epub.js é
  sandbox sem scripts (`allowScriptedContent` padrão = false).

## Fora de escopo
MOBI/AZW3, anotações, modo offline, progresso por usuário (o app tem um usuário só).
