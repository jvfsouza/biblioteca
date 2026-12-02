# Arquitetura da Biblioteca Virtual

## 0. Decisões de escopo (versão 1)

| Tema | Decisão |
|---|---|
| Uso | Pessoal. Roda no PC do dono. |
| Acesso externo | Cloudflare Tunnel (`cloudflared`) expondo o servidor local no subdomínio `biblio.jvsouza…` (domínio a confirmar). Nenhuma porta aberta no roteador. |
| Autenticação | Básica, com o objetivo principal de **bloquear crawlers e acessos anônimos**, não de gerenciar usuários. Detalhes na seção 8. |
| Leitura | **Só download.** Sem leitor no navegador. |
| Remoção | **Lixeira (soft delete).** `DELETE` só marca `excluido = 1`; nada é apagado de verdade. |
| Listagens | Todas paginadas, com ordenação e filtros (seção 5). |
| Lixeira | Itens ficam para sempre; não há exclusão definitiva pelo sistema. |
| Formatos aceitos | PDF, EPUB, MOBI, AZW3. |
| Interface | HTML gerado pelo servidor (Jinja2) + HTMX, responsivo para celular. |
| Login | Feito no próprio app (sem Cloudflare Access). |

## 1. Visão geral

O sistema tem quatro camadas: a interface, a API, os serviços e o armazenamento.
O armazenamento é dividido em **dois bancos independentes** e um **local de arquivos**.

```mermaid
flowchart TB
    subgraph Interface
        CF[Cloudflare Tunnel<br/>biblio.jvsouza…]
        UI[Site web<br/>busca, download, cadastro, lixeira]
        PASTA[Pasta de entrada<br/>importação automática]
    end

    subgraph API[API - FastAPI]
        R1[/livros/]
        R2[/arquivos/]
        R3[/importar/]
    end

    subgraph Servicos[Serviços]
        CAT[CatalogoService]
        ARQ[ArquivosService]
        META[MetadadosService<br/>Open Library / Google Books]
        IMP[Importador]
        VER[Verificador de consistência]
    end

    subgraph Armazenamento
        DB1[(catalogo.db<br/>livros + localizacao_id)]
        DB2[(arquivos.db<br/>localizacao_id + storage_key)]
        ST[[Storage de arquivos<br/>pasta local ou S3/R2]]
    end

    CF --> AUTH[Autenticação<br/>sessão por cookie]
    AUTH --> UI
    UI --> API
    PASTA --> IMP
    R1 --> CAT
    R2 --> ARQ
    R3 --> IMP
    IMP --> META
    IMP --> CAT
    IMP --> ARQ
    CAT --> DB1
    ARQ --> DB2
    ARQ --> ST
    VER --> DB1
    VER --> DB2
    VER --> ST
```

Regra principal: **o catálogo nunca sabe onde o arquivo está**. Ele só guarda o
`localizacao_id`. Só o `ArquivosService` acessa o `arquivos.db` e o storage.

## 2. Componentes

| Componente | Responsabilidade |
|---|---|
| **Site web** | Buscar e listar livros, ver detalhes, baixar, cadastrar (por ISBN ou upload), gerenciar a lixeira. |
| **Autenticação** | Middleware que exige sessão válida em todas as rotas, exceto `/login` e `/robots.txt`. |
| **API (FastAPI)** | Recebe as requisições e chama os serviços. Não tem regra de negócio. |
| **CatalogoService** | Cria, edita, busca e remove livros, autores e categorias no `catalogo.db`. |
| **ArquivosService** | Salva arquivos no storage, registra no `arquivos.db`, resolve `localizacao_id` → link. |
| **MetadadosService** | Busca título, autores, capa etc. pelo ISBN em APIs públicas, ou lê os metadados embutidos no EPUB/PDF. |
| **Importador** | Orquestra o cadastro completo: arquivo + metadados + livro. Usado pelo upload e pela pasta de entrada. |
| **Verificador** | Rotina periódica que encontra inconsistências entre os dois bancos e o storage. |
| **Storage** | Interface com duas implementações: `StorageLocal` (pasta) e `StorageS3` (nuvem). Trocar uma pela outra não mexe nos bancos. |

## 3. Modelo de dados

```mermaid
erDiagram
    LIVROS ||--o{ LIVRO_AUTOR : tem
    AUTORES ||--o{ LIVRO_AUTOR : escreveu
    LIVROS ||--o{ LIVRO_CATEGORIA : tem
    CATEGORIAS ||--o{ LIVRO_CATEGORIA : agrupa
    LIVROS }o..o{ ARQUIVOS : "localizacao_id (entre bancos)"

    LIVROS {
        uuid id PK
        text titulo
        text subtitulo
        text isbn
        int ano
        text editora
        text idioma
        text sinopse
        text capa_url
        uuid localizacao_id
        bool excluido
        datetime excluido_em
        datetime criado_em
        datetime atualizado_em
    }
    ARQUIVOS {
        uuid id PK
        uuid localizacao_id
        text storage_key
        text formato
        int tamanho_bytes
        text sha256
        bool excluido
        datetime excluido_em
        datetime criado_em
    }
```

- **Lixeira:** `livros` e `arquivos` têm `excluido` (0/1, padrão 0) e `excluido_em`.
  Todas as consultas normais filtram `excluido = 0`. Excluir um livro marca o livro
  e os arquivos dele; restaurar desmarca os dois. O arquivo físico continua no storage.

- `catalogo.db`: `livros`, `autores`, `livro_autor`, `categorias`, `livro_categoria`.
- `arquivos.db`: `arquivos`. Várias linhas podem ter o mesmo `localizacao_id`
  (uma por formato: PDF, EPUB...). `progresso_leitura` (arquivo_id → posição de leitura:
  página do PDF ou CFI do EPUB, `atualizado_em`), criada por `create_all` em bancos existentes.
- A linha pontilhada não é uma chave estrangeira real, porque os bancos são separados.
  Quem garante a ligação é o código e o Verificador.

## 4. Fluxos principais

### 4.1 Adicionar um livro (upload de arquivo)

```mermaid
sequenceDiagram
    actor U as Usuário
    participant API
    participant IMP as Importador
    participant META as Metadados
    participant ARQ as ArquivosService
    participant ST as Storage
    participant DB2 as arquivos.db
    participant CAT as CatalogoService
    participant DB1 as catalogo.db

    U->>API: envia arquivo (+ ISBN opcional)
    API->>IMP: importar(arquivo, isbn)
    IMP->>ARQ: calcular sha256
    ARQ->>DB2: já existe esse hash?
    alt duplicado
        IMP-->>U: aviso: livro já cadastrado
    else novo
        IMP->>META: buscar metadados (ISBN ou arquivo)
        META-->>IMP: título, autores, capa...
        IMP->>ARQ: salvar(arquivo) → gera localizacao_id
        ARQ->>ST: grava arquivo
        ARQ->>DB2: insere linha em arquivos
        IMP->>CAT: criar livro(metadados, localizacao_id)
        CAT->>DB1: insere livro
        IMP-->>U: livro cadastrado (usuário pode revisar os dados)
    end
```

**Ordem de gravação:** storage → `arquivos.db` → `catalogo.db`.
Como não há transação entre os dois bancos, se um passo falhar o Importador desfaz
os anteriores. Se mesmo assim sobrar algo (queda de energia, por exemplo), o
Verificador encontra depois. Gravar o catálogo por último garante que nenhum livro
apareça na busca sem arquivo.

### 4.2 Adicionar só pelo ISBN (sem arquivo ainda)

1. Usuário digita o ISBN.
2. `MetadadosService` preenche os dados.
3. Livro é criado com `localizacao_id` vazio ("sem arquivo").
4. Depois, ao enviar o arquivo, o sistema gera o `localizacao_id` e atualiza o livro.

### 4.3 Adicionar um formato a um livro existente

Só o banco 2 muda: nova linha em `arquivos` com o mesmo `localizacao_id` do livro.

### 4.4 Baixar um livro

```mermaid
sequenceDiagram
    actor U as Usuário
    participant API
    participant CAT as CatalogoService
    participant ARQ as ArquivosService
    participant ST as Storage

    U->>API: GET /livros/{id}
    API->>CAT: buscar livro
    CAT-->>API: dados + localizacao_id
    API->>ARQ: listar arquivos(localizacao_id)
    ARQ-->>API: formatos disponíveis
    API-->>U: página do livro com botões PDF / EPUB
    U->>API: GET /arquivos/{arquivo_id}/download
    API->>ARQ: gerar link(storage_key)
    ARQ->>ST: arquivo local ou URL assinada (S3)
    ST-->>U: arquivo
```

### 4.5 Pasta de entrada

O Importador observa uma pasta (ex.: `entrada/`). Cada arquivo novo passa pelo fluxo 4.1
usando os metadados embutidos no arquivo. Depois de importado, ele é removido da pasta;
se falhar, vai para `entrada/erros/` com um log explicando o motivo.

### 4.6 Verificação de consistência

Roda sob demanda ou agendada e gera um relatório com:

- livros cujo `localizacao_id` não existe em `arquivos.db`;
- `localizacao_id` em `arquivos.db` que nenhum livro usa (arquivos órfãos);
- linhas em `arquivos.db` cujo arquivo sumiu do storage;
- arquivos cujo `sha256` não bate mais (corrompidos).

Por padrão ele só relata; corrigir (apagar órfãos, por exemplo) é uma ação manual.

## 5. API (primeira versão)

> Implementação: as rotas JSON abaixo ficam sob o prefixo `/api` (ex.: `GET /api/livros`).
> As páginas HTML usam rotas próprias (`/`, `/livros/{id}`, `/adicionar`, `/lixeira`...).
> Download (`/arquivos/{id}/download`), capa (`/livros/{id}/capa`), `/login`,
> `/logout` e `/robots.txt` ficam sem prefixo.

| Método | Rota | Função |
|---|---|---|
| GET | `/login` · POST `/login` · POST `/logout` | autenticação |
| GET | `/livros` | listar/buscar livros (paginado, ver abaixo) |
| GET | `/livros/{id}` | detalhes + formatos disponíveis |
| POST | `/livros` | criar livro manualmente ou por ISBN |
| PATCH | `/livros/{id}` | editar metadados |
| DELETE | `/livros/{id}` | **mover para a lixeira** (soft delete) |
| POST | `/livros/{id}/arquivos` | enviar arquivo / novo formato |
| DELETE | `/arquivos/{id}` | mover um formato para a lixeira |
| GET | `/arquivos/{id}/download` | baixar |
| GET | `/arquivos/{id}/conteudo` · `/arquivos/{id}/ler` | leitor no navegador (PDF/EPUB; 404 na lixeira) |
| GET · PUT/POST | `/arquivos/{id}/progresso` | posição de leitura sincronizada (JSON) |
| GET | `/lixeira` | listar itens excluídos (paginado) |
| POST | `/lixeira/{id}/restaurar` | restaurar livro (e seus arquivos) |
| POST | `/importar` | upload que cria o livro automaticamente |
| GET | `/metadados/isbn/{isbn}` | pré-visualizar dados antes de salvar |
| GET | `/autores`, `/categorias` | listas paginadas para filtros |
| GET | `/verificacao` | relatório de consistência |
| GET | `/robots.txt` | `Disallow: /` (público) |

### Paginação, ordenação e filtros (padrão em todas as listagens)

- Parâmetros: `pagina` (padrão 1), `por_pagina` (padrão 24, máximo 100).
- Ordenação: `ordem=titulo|autor|ano|criado_em` e `direcao=asc|desc`
  (padrão: `criado_em desc`, os mais recentes primeiro).
- Filtros de `/livros`: `q` (título, subtítulo, autor, ISBN; sem diferenciar
  acentos e maiúsculas), `autor`, `categoria`, `idioma`, `formato`, `ano_min`, `ano_max`,
  `sem_arquivo=true`.
- Resposta: `{ itens: [...], pagina, por_pagina, total, total_paginas }`.
- No site, os filtros e a página ficam na URL (dá para salvar e compartilhar uma busca).

## 6. Estrutura de pastas do projeto

```
biblioteca/
├── app/
│   ├── main.py              # inicia a API
│   ├── api/                 # rotas (livros, arquivos, importar)
│   ├── servicos/            # catalogo, arquivos, metadados, importador, verificador
│   ├── bancos/
│   │   ├── catalogo.py      # conexão + tabelas do catalogo.db
│   │   └── arquivos.py      # conexão + tabelas do arquivos.db
│   ├── storage/
│   │   ├── base.py          # interface Storage
│   │   ├── local.py
│   │   └── s3.py            # depois
│   └── web/                 # templates HTML
├── dados/
│   ├── catalogo.db
│   ├── arquivos.db
│   └── livros/              # arquivos dos livros (StorageLocal)
├── entrada/                 # pasta de importação automática
├── tests/
└── ARQUITETURA.md
```

## 7. Tecnologias

| Item | Escolha inicial | Evolução |
|---|---|---|
| Linguagem / API | Python + FastAPI | — |
| Bancos | 2 arquivos SQLite | PostgreSQL (2 bancos ou 2 schemas) |
| Acesso a dados | SQLAlchemy | — |
| Arquivos | Pasta local | S3 / Cloudflare R2 |
| Interface | HTML + Jinja2 + HTMX | Front-end separado, se necessário |
| Busca | `LIKE` / FTS5 do SQLite | Meilisearch |
| Metadados | API Open Library, Google Books; `ebooklib` (EPUB), `pypdf` (PDF) | — |

## 8. Autenticação e exposição pela internet

Objetivo: impedir crawlers, bots e acessos anônimos. Não é um sistema de contas.

- **Login único:** usuário e senha definidos no `.env` (senha guardada como hash).
- **Sessão:** cookie assinado, `HttpOnly`, `Secure`, `SameSite=Lax`, válido por N dias.
- **Tudo protegido:** qualquer rota sem sessão redireciona para `/login`
  (ou responde 401 na API). Downloads também exigem sessão.
- **Anti-bot:** `robots.txt` com `Disallow: /`, cabeçalho `X-Robots-Tag: noindex`,
  e limite de tentativas de login por IP (5 falhas em 15 min), usando o IP real
  enviado pela Cloudflare em `CF-Connecting-IP`.
- **Rate limit (todas as rotas, por IP, token bucket):** geral 240 req/min (rajada 120),
  downloads 30/min (rajada 10), uploads 20/min (rajada 10). Excedeu → `429` com
  `Retry-After`. `/static` e `/saude` não contam. Valores ajustáveis no `.env`.
- **Cloudflare Tunnel:** `cloudflared` roda como serviço no Windows e encaminha
  `https://biblio.jvsouza…` para `http://127.0.0.1:8000`. O servidor escuta só em
  `127.0.0.1`, então não fica acessível direto pela rede.
- **Limite de upload:** o plano gratuito da Cloudflare aceita requisições de até
  **100 MB**. Arquivos maiores precisam ser adicionados pela pasta `entrada/` no PC.

## 9. Backup

Os três itens precisam ser copiados **juntos e no mesmo momento**: `catalogo.db`,
`arquivos.db` e a pasta `dados/livros/`. Restaurar só um deles gera inconsistência
(que o Verificador vai acusar).
