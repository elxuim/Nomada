// Funções partilhadas por todas as páginas do Nomada.
"use strict";

const ICONES = {
  logo: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="m16.2 7.8-2.1 6.3-6.3 2.1 2.1-6.3z"/></svg>',
  livro: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/></svg>',
  mapa: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3 3 6v15l6-3 6 3 6-3V3l-6 3z"/><path d="M9 3v15M15 6v15"/></svg>',
  pasta: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
  escola: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 10 12 5 2 10l10 5z"/><path d="M6 12v5c3 2 9 2 12 0v-5"/></svg>',
  cruz: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3h6v6h6v6h-6v6H9v-6H3V9h6z"/></svg>',
};

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function tamanho(bytes) {
  if (bytes == null) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (bytes >= 1024 && i < u.length - 1) { bytes /= 1024; i++; }
  return bytes.toLocaleString("pt-PT", { maximumFractionDigits: i ? 1 : 0 }) + " " + u[i];
}

// Os serviços correm noutras portas do mesmo computador.
function urlServico(porta, caminho = "/") {
  return `${location.protocol}//${location.hostname}:${porta}${caminho}`;
}

async function api(caminho) {
  const r = await fetch(caminho);
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}

function cabecalho(ativo) {
  const links = [
    ["/", "Início"], ["/mapa", "Mapa"], ["/biblioteca", "Biblioteca"], ["/emergencia", "Emergência"],
  ];
  const el = document.createElement("header");
  el.className = "topo";
  el.innerHTML = `<a class="marca" href="/">${ICONES.logo} Nomada</a>
    <nav>${links.map(([h, t]) => `<a href="${h}" class="${h === ativo ? "ativo" : ""}">${t}</a>`).join("")}</nav>`;
  document.body.prepend(el);
}
