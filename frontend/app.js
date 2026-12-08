// Balam: panel de vigilancia. Consulta la API cada pocos segundos y dibuja el estado.
const API = "/api";
const CADA_MS = 3000;

const CLASES = {
  "evasion":       { nombre: "Evasión VPN/proxy",   nivel: "alta" },
  "amenaza":       { nombre: "Amenazas",            nivel: "alta" },
  "admin-fallido": { nombre: "Login admin fallido", nivel: "alta" },
  "vpn-fallido":   { nombre: "Login VPN fallido",   nivel: "media" },
  "web":           { nombre: "Sitios bloqueados",   nivel: "media" },
  "app":           { nombre: "Apps bloqueadas",     nivel: "baja" },
};
const ORDEN_EDIFICIOS = ["Preescolar", "Primaria", "Media", "Gimnasio", "Cafetería", "Contenedor", "Otro"];

let filtro = "todas";
let privado = leerPreferencia();
let alertasVistas = new Set();
let primeraCarga = true;

const $ = (id) => document.getElementById(id);

// ---------- utilidades ----------
function leerPreferencia() {
  try { return localStorage.getItem("balam-privado") === "1"; } catch { return false; }
}
function guardarPreferencia() {
  try { localStorage.setItem("balam-privado", privado ? "1" : "0"); } catch { /* sin almacenamiento */ }
}
function escapar(texto) {
  return String(texto ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
// Modo privacidad: oculta nombres de equipos y la parte final de las IPs (datos de menores)
function ocultar(texto) {
  let t = String(texto ?? "");
  if (!privado) return t;
  const infra = (ip) => ip.startsWith("192.168.");          // equipos de IT: no son datos privados
  t = t.replace(/([A-Za-z0-9][A-Za-z0-9._-]*) \((\d+\.\d+)(\.\d+\.\d+)\)/g,
    (todo, nombre, red, resto) => infra(red + resto) ? todo : `Equipo ••• (${red}.•.•)`);
  t = t.replace(/\b(\d+\.\d+)(\.\d+\.\d+)\b/g, (todo, red, resto) => infra(red + resto) ? todo : `${red}.•.•`);
  return t;
}
function hora(epoch) {
  return new Date(epoch * 1000).toLocaleTimeString("es-HN", { hour: "2-digit", minute: "2-digit", hour12: false });
}
function hace(epoch) {
  const s = Math.max(0, Date.now() / 1000 - epoch);
  if (s < 60) return `hace ${Math.floor(s)} s`;
  if (s < 3600) return `hace ${Math.floor(s / 60)} min`;
  return `hace ${(s / 3600).toFixed(1)} h`;
}
function numero(n) { return Number(n || 0).toLocaleString("es-HN"); }

async function pedir(ruta, opciones) {
  const r = await fetch(API + ruta, opciones);
  if (!r.ok) throw new Error(`${ruta}: ${r.status}`);
  return r.json();
}

// ---------- dibujo ----------
function pintarKpis(equipos, alertas, seg) {
  const c = equipos.conteo;
  $("k-arriba").textContent = c.arriba;
  $("k-total").textContent = `/ ${equipos.total}`;
  $("k-equipos-nota").textContent = c.caido
    ? `${c.caido} sin respuesta`
    : (c.pendiente ? "Primera revisión en curso…" : "Todos responden");
  $("kpi-equipos").className = "kpi " + (c.caido ? "alta" : "ok");

  const activas = alertas.activas;
  const altas = activas.filter((a) => a.severidad === "alta").length;
  $("k-alertas").textContent = activas.length;
  $("k-alertas-nota").textContent = activas.length ? `${altas} críticas · ${activas.length - altas} advertencias` : "Sin novedades";
  $("kpi-alertas").className = "kpi " + (altas ? "alta" : activas.length ? "media" : "ok");

  const h = seg.ultima_hora;
  $("k-evasion").textContent = numero(h.evasion);
  $("kpi-evasion").className = "kpi " + (h.evasion ? "alta" : "ok");
  const ataques = h.amenaza + h["admin-fallido"] + h["vpn-fallido"];
  $("k-amenazas").textContent = numero(ataques);
  $("kpi-amenazas").className = "kpi " + (ataques ? "alta" : "ok");

  $("k-logs").textContent = numero(seg.logs_recibidos);
  const ult = seg.ultimo_log_hace;
  $("k-logs-nota").textContent = ult === null ? "Esperando al FortiGate" : `Último log hace ${ult < 1 ? "<1" : Math.round(ult)} s`;
  $("kpi-logs").className = "kpi " + (ult === null || ult > 120 ? "media" : "ok");

  const estado = $("estado-general");
  if (altas) { estado.className = "estado-general alta"; estado.textContent = `${altas} alerta${altas > 1 ? "s" : ""} crítica${altas > 1 ? "s" : ""}`; }
  else if (activas.length) { estado.className = "estado-general media"; estado.textContent = `${activas.length} advertencia${activas.length > 1 ? "s" : ""}`; }
  else { estado.className = "estado-general ok"; estado.textContent = "Red protegida"; }
}

function pintarAlertas(alertas) {
  const lista = alertas.activas
    .filter((a) => filtro === "todas" || a.categoria === filtro)
    .sort((a, b) => (a.severidad === b.severidad ? b.desde - a.desde : a.severidad === "alta" ? -1 : 1));
  const ul = $("alertas");
  if (!lista.length) {
    ul.innerHTML = `<li class="vacio"><b>Todo en orden</b>Balam sigue vigilando la red.</li>`;
    return;
  }
  const etiquetas = { seguridad: "Seguridad", disponibilidad: "Red" };
  ul.innerHTML = lista.map((a) => {
    const nueva = !primeraCarga && !alertasVistas.has(a.id) ? " nuevo" : "";
    return `<li class="alerta ${a.severidad}${nueva}">
      <span class="alerta-titulo"><span class="etiqueta ${a.categoria}">${etiquetas[a.categoria] || a.categoria}</span>${escapar(ocultar(a.titulo))}</span>
      <time class="alerta-tiempo">${hace(a.desde)}</time>
      <span class="alerta-mensaje">${escapar(ocultar(a.mensaje))}</span>
    </li>`;
  }).join("");
  alertas.activas.forEach((a) => alertasVistas.add(a.id));
}

function siglas(e) {
  if (e.tipo === "firewall") return "FW";
  if (e.tipo === "servidor") return "SV";
  if (e.tipo === "switch") return "SW";
  return "";
}

function pintarEdificios(equipos) {
  const grupos = {};
  equipos.equipos.forEach((e, i) => { (grupos[e.edificio] ||= []).push({ ...e, i }); });
  const nombres = Object.keys(grupos).sort((a, b) => {
    const ia = ORDEN_EDIFICIOS.indexOf(a), ib = ORDEN_EDIFICIOS.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  $("edificios").innerHTML = nombres.map((n) => {
    const lista = grupos[n].sort((a, b) => (a.tipo === "ap") - (b.tipo === "ap"));
    const arriba = lista.filter((e) => e.estado === "arriba").length;
    const fichas = lista.map((e) => {
      const lento = e.estado === "arriba" && e.latencia_ms > 150;
      const clase = e.estado === "caido" ? "caido" : e.estado === "pendiente" ? "pendiente" : lento ? "lento" : "";
      return `<span class="ficha ${e.tipo === "ap" ? "ap" : ""} ${clase}" data-i="${e.i}">${siglas(e)}</span>`;
    }).join("");
    return `<div class="edificio">
      <div class="edificio-cabeza"><b>${escapar(n)}</b><span class="${arriba < lista.length ? "mal" : ""}">${arriba}/${lista.length}</span></div>
      <div class="fichas">${fichas}</div>
    </div>`;
  }).join("");
  document.querySelectorAll(".ficha").forEach((f) => {
    f.addEventListener("mouseenter", () => {
      const e = equipos.equipos[f.dataset.i];
      const estado = { arriba: "en línea", caido: "SIN RESPUESTA", pendiente: "revisando…" }[e.estado];
      const lat = e.estado === "arriba" ? ` · ${e.latencia_ms} ms` : "";
      $("detalle-equipo").innerHTML = `<b>${escapar(e.nombre)}</b> · ${escapar(e.modelo)} · ${e.ip}<br>${estado}${lat} · ${hace(e.cambio)} en este estado`;
    });
  });
}

function pintarActividad(seg) {
  const h = seg.ultima_hora;
  const max = Math.max(1, ...Object.values(h));
  $("barras").innerHTML = Object.entries(CLASES).map(([clave, c]) => `
    <div class="barra-fila">
      <span>${c.nombre}</span>
      <div class="barra-pista"><div class="barra-relleno ${c.nivel}" style="width:${(h[clave] / max) * 100}%"></div></div>
      <span class="barra-num">${numero(h[clave])}</span>
    </div>`).join("");
  $("top").innerHTML = seg.top_equipos.length
    ? seg.top_equipos.map((t) => `<li><span>${escapar(ocultar(t.equipo ? `${t.equipo} (${t.ip})` : t.ip))} <small>${escapar(t.zona)}</small></span><span class="num">${numero(t.bloqueos)}</span></li>`).join("")
    : `<li class="vacio">Sin bloqueos en la última hora.</li>`;
}

function pintarEventos(seg) {
  const ul = $("eventos");
  if (!seg.ultimos.length) {
    ul.innerHTML = `<li class="vacio">Sin evasiones, amenazas ni ataques recientes.</li>`;
    return;
  }
  ul.innerHTML = seg.ultimos.map((e) => {
    const c = CLASES[e.clase] || { nombre: e.clase, nivel: "baja" };
    const quien = e.equipo ? `${e.equipo} (${e.srcip})` : e.srcip;
    const origen = e.zona === "Internet" ? `${quien} · ${e.pais || "Internet"}` : `${quien} · ${e.zona}`;
    return `<li class="evento">
      <time>${hora(e.hora)}</time>
      <span class="clase ${c.nivel}">${c.nombre}</span>
      <span>${escapar(ocultar(e.detalle || "—"))}<br><small>${escapar(ocultar(origen))}</small></span>
    </li>`;
  }).join("");
}

function pintarHistorial(alertas) {
  const ultimos = alertas.historial.slice(-12).reverse();
  $("historial").innerHTML = ultimos.length
    ? ultimos.map((h) => `<li>
        <time>${hora(h.hora)}</time>
        <span class="${h.evento === "resuelta" ? "res" : `det ${h.severidad}`}">${h.evento === "resuelta" ? "Resuelta" : "Detectada"}</span>
        <span>${escapar(ocultar(h.titulo))}</span>
      </li>`).join("")
    : `<li class="vacio">Sin movimientos todavía.</li>`;
}

// ---------- ciclo principal ----------
async function actualizar() {
  try {
    const [equipos, alertas, seg] = await Promise.all([pedir("/equipos"), pedir("/alertas"), pedir("/seguridad")]);
    pintarKpis(equipos, alertas, seg);
    pintarAlertas(alertas);
    pintarEdificios(equipos);
    pintarActividad(seg);
    pintarEventos(seg);
    pintarHistorial(alertas);
    $("conexion").className = "conexion ok";
    primeraCarga = false;
  } catch (error) {
    $("conexion").className = "conexion error";
    $("estado-general").className = "estado-general alta";
    $("estado-general").textContent = "Sin conexión con el servidor";
    console.error(error);
  }
}

async function cargarServidor() {
  try {
    const s = await pedir("/sistema");
    $("servidor").textContent = `Servidor ${s.host} · ${s.distribucion} · Python ${s.python}`;
  } catch { /* opcional */ }
}

function pintarPrivacidad() {
  $("privacidad").classList.toggle("activo", privado);
  $("privacidad-texto").textContent = privado ? "Identidades ocultas" : "Identidades visibles";
}

// ---------- eventos de la interfaz ----------
$("privacidad").addEventListener("click", () => {
  privado = !privado;
  guardarPreferencia();
  pintarPrivacidad();
  actualizar();
});

$("filtros").addEventListener("click", (ev) => {
  const b = ev.target.closest(".filtro");
  if (!b) return;
  filtro = b.dataset.cat;
  document.querySelectorAll(".filtro").forEach((x) => x.classList.toggle("activo", x === b));
  actualizar();
});

document.addEventListener("keydown", (ev) => {        // tecla D: mostrar/ocultar modo demostración
  if (ev.key.toLowerCase() === "d" && !ev.metaKey && !ev.ctrlKey) $("demo").hidden = !$("demo").hidden;
});

$("demo").addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-sim]");
  if (!b) return;
  b.disabled = true;
  try {
    await pedir("/seguridad/simular", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tipo: b.dataset.sim }),
    });
    await actualizar();
  } finally { b.disabled = false; }
});

setInterval(() => { $("reloj").textContent = new Date().toLocaleTimeString("es-HN", { hour12: false }); }, 1000);

pintarPrivacidad();
cargarServidor();
actualizar();
setInterval(actualizar, CADA_MS);
