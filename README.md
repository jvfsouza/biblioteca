# Biblioteca

Biblioteca virtual pessoal: catálogo de livros com download dos arquivos (PDF, EPUB, MOBI, AZW3),
rodando no PC e acessível em `https://biblio.jvsouza.dev` via Cloudflare Tunnel.

Arquitetura completa em [ARQUITETURA.md](ARQUITETURA.md). Resumo:

- `dados/catalogo.db` — livros, autores, categorias e o `localizacao_id` de cada livro.
- `dados/arquivos.db` — `localizacao_id` → arquivos (um por formato) e onde estão no storage.
- `dados/livros/` — os arquivos em si. `dados/capas/` — capas.
- Excluir nunca apaga: vai para a lixeira (`excluido = 1`) e pode ser restaurado.

## Instalação

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.cli configurar
```

## Rodar

```powershell
.\.venv\Scripts\python.exe -m app.cli servir
```

Abre em <http://127.0.0.1:8000>. Para iniciar sozinho a cada login no Windows (em segundo plano):

```powershell
.\scripts\registrar-inicializacao.ps1
```

Logs em `dados\servidor.log`.

## Adicionar livros

- **Pelo site:** Adicionar → enviar arquivo (metadados preenchidos pelo próprio arquivo e pelo ISBN),
  só ISBN, ou manual. Limite de 100 MB por upload (limite da Cloudflare).
- **Pasta `entrada/`:** solte arquivos nela; a cada ~10 s eles são importados e removidos da pasta.
  Os que falharem vão para `entrada/erros/` com um `.log` explicando o motivo.
- **Em lote, de qualquer pasta** (não apaga os originais):

```powershell
.\.venv\Scripts\python.exe -m app.cli importar "D:\Meus livros" -r
```

Nomes no formato `Autor - Título.pdf` ajudam quando o arquivo não tem metadados.

## Cloudflare Tunnel (biblio.jvsouza.dev)

O servidor escuta só em `127.0.0.1:8000`, então nenhuma porta precisa ser aberta no roteador.

Já existe um serviço `cloudflared` rodando neste PC (túnel gerenciado pelo painel). Para usar o mesmo túnel:

1. Cloudflare → **Zero Trust → Networks → Tunnels** → seu túnel → **Public Hostname → Add**.
2. Subdomain `biblio`, Domain `jvsouza.dev`, Type `HTTP`, URL `localhost:8000`.
3. Salvar. O DNS é criado automaticamente.

Alternativa (túnel novo, configurado por arquivo):

```powershell
cloudflared tunnel login
```

```powershell
cloudflared tunnel create biblioteca
```

```powershell
cloudflared tunnel route dns biblioteca biblio.jvsouza.dev
```

Depois crie `%USERPROFILE%\.cloudflared\config.yml` com:

```yaml
tunnel: biblioteca
credentials-file: C:\Users\<voce>\.cloudflared\<ID-DO-TUNEL>.json
ingress:
  - hostname: biblio.jvsouza.dev
    service: http://localhost:8000
  - service: http_status:404
```

```powershell
cloudflared tunnel run biblioteca
```

## Manutenção

```powershell
.\.venv\Scripts\python.exe -m app.cli verificar --hash
```

```powershell
.\scripts\backup.ps1 -Destino D:\Backups
```

O backup copia os dois bancos, os arquivos e as capas juntos, num único `.zip`.

## Testes

```powershell
.\.venv\Scripts\python.exe -m pytest
```
