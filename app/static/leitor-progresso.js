// Progresso de leitura sincronizado com o servidor (fonte da verdade).
// Usado pelo leitor de PDF (pdfjs-config.js) e de EPUB (leitor_epub.html).
// Ver docs/specs/leitor-pdf.md.
(function () {
  "use strict";
  var ESPERA_MS = 1500;

  window.ProgressoLeitura = function (arquivoId) {
    var url = "/arquivos/" + encodeURIComponent(arquivoId) + "/progresso";
    var pendente = null, ultimoSalvo = null, timer = null;

    function enviar(fim) {
      if (timer) { clearTimeout(timer); timer = null; }
      if (pendente === null || pendente === ultimoSalvo) return;
      var posicao = pendente;
      // fetch keepalive (e não sendBeacon): permite PUT com application/json,
      // que é o que o servidor exige (proteção contra POST de outro site).
      fetch(url, {
        method: "PUT", keepalive: !!fim, credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ posicao: posicao }),
      }).then(function (r) { if (r.ok) ultimoSalvo = posicao; }).catch(function () {});
    }

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "hidden") enviar(true);
    });
    window.addEventListener("pagehide", function () { enviar(true); });

    return {
      carregar: function () {
        return fetch(url, { credentials: "same-origin", cache: "no-store" })
          .then(function (r) { return r.ok ? r.json() : { posicao: null }; })
          .then(function (j) { ultimoSalvo = j.posicao; return j.posicao; })
          .catch(function () { return null; });
      },
      salvar: function (posicao) {
        pendente = String(posicao);
        if (timer) clearTimeout(timer);
        timer = setTimeout(function () { enviar(false); }, ESPERA_MS);
      },
      agora: function () { enviar(true); },
    };
  };
})();
