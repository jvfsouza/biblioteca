// Configuração do PDF.js vendorizado (app/static/pdfjs/). Carregado por
// web/viewer.html (patch de 1 linha documentado em pdfjs/VERSAO.txt).
// Ver docs/specs/leitor-pdf.md.
(function () {
  "use strict";
  var RANGE_CHUNK = 1024 * 1024; // 1 MiB (padrão 64 KiB geraria requisições demais)
  var params = new URLSearchParams(window.location.search);
  var titulo = params.get("titulo");
  var arquivoId = params.get("arquivo");
  var hashExplicito = window.location.hash.length > 1; // ex.: #page=10 na URL tem prioridade

  // Progresso no servidor: script compartilhado com o leitor de EPUB. document.write
  // durante o parse = carregamento síncrono (mesma origem), antes do viewer.
  if (arquivoId) document.write('<script src="../../leitor-progresso.js"><\/script>');

  document.addEventListener("webviewerloaded", function () {
    var opcoes = window.PDFViewerApplicationOptions;
    var app = window.PDFViewerApplication;
    opcoes.setAll({
      disablePreferences: true, // senão as preferências salvas sobrescrevem o que vem abaixo
      disableAutoFetch: true,   // baixa só as páginas visitadas
      disableStream: true,
      defaultUrl: "",           // sem ?file= não tenta abrir o PDF de exemplo (removido)
      isEvalSupported: false,
      localeProperties: { lang: "pt-BR" },
    });
    // rangeChunkSize não é uma AppOption: injeta nos parâmetros do getDocument.
    var abrir = app.open;
    var progresso = arquivoId && window.ProgressoLeitura ? window.ProgressoLeitura(arquivoId) : null;
    var paginaServidor = null;
    app.open = function (args) {
      var self = this, abrirArgs = Object.assign({ rangeChunkSize: RANGE_CHUNK }, args);
      if (!progresso) return abrir.call(self, abrirArgs);
      // Busca a posição salva antes de abrir, para usá-la na vista inicial.
      return progresso.carregar().then(function (pos) {
        var n = parseInt(pos, 10);
        paginaServidor = n > 0 ? n : null;
        return abrir.call(self, abrirArgs);
      });
    };
    if (arquivoId) {
      // A página do servidor sobrepõe a memória local do PDF.js (localStorage/histórico).
      var vistaInicial = app.setInitialView;
      app.setInitialView = function (hash, opts) {
        if (paginaServidor && !hashExplicito) {
          this.initialBookmark = null;
          hash = "page=" + paginaServidor;
        }
        return vistaInicial.call(this, hash, opts);
      };
      app.initializedPromise.then(function () {
        app.eventBus.on("pagechanging", function (evt) {
          if (progresso && app.isInitialViewSet && evt.pageNumber) progresso.salvar(evt.pageNumber);
        });
      });
    }
    // Título da aba = título do livro (quando informado).
    if (titulo) {
      var definirTitulo = app.setTitle;
      app.setTitle = function () { return definirTitulo.call(this, titulo); };
    }
  });
})();
