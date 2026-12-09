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
let equiposActuales = [];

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

function estadoDe(e) {
  if (e.estado === "caido") return "caido";
  if (e.estado === "pendiente") return "pendiente";
  return e.latencia_ms > 150 ? "lento" : "arriba";
}

function pintarEdificios(equipos) {
  equiposActuales = equipos.equipos;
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
  // agrupa eventos repetidos (mismo tipo, detalle y equipo) para no llenar la lista
  const grupos = [];
  for (const e of seg.ultimos) {
    const clave = `${e.clase}|${e.detalle}|${e.srcip}`;
    const g = grupos.find((x) => x.clave === clave);
    if (g) g.veces++; else grupos.push({ ...e, clave, veces: 1 });
  }
  ul.innerHTML = grupos.map((e) => {
    const c = CLASES[e.clase] || { nombre: e.clase, nivel: "baja" };
    const quien = e.equipo ? `${e.equipo} (${e.srcip})` : e.srcip;
    const origen = e.zona === "Internet" ? `${quien} · ${e.pais || "Internet"}` : `${quien} · ${e.zona}`;
    const veces = e.veces > 1 ? `<span class="veces">×${e.veces}</span>` : "";
    return `<li class="evento">
      <time>${hora(e.hora)}</time>
      <span class="clase ${c.nivel}">${c.nombre}</span>
      <span>${escapar(ocultar(e.detalle || "—"))}${veces}<br><small>${escapar(ocultar(origen))}</small></span>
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

// ---------- explorar: tablas de detalle ----------
let vista = "red";
let filasExplorar = [];
let ultimoExplorar = 0;
const TIPOS = { ap: "Punto de acceso", firewall: "Firewall", servidor: "Servidor", switch: "Switch" };
const quienEs = (nombre, ip) => ocultar(nombre ? `${nombre} (${ip})` : ip);

function celdaEstado(e) {
  const est = estadoDe(e);
  const texto = { arriba: "En línea", lento: "Lento", caido: "Sin respuesta", pendiente: "Revisando" }[est];
  return `<span class="estado ${est === "arriba" ? "" : est}">${texto}</span>`;
}

// cada vista dice de dónde vienen los datos, sus columnas y cómo se dibuja cada fila
const VISTAS = {
  red: {
    nota: "Todos los equipos que Balam revisa con ping cada 20 segundos.",
    columnas: ["Estado", "Equipo", "Tipo", "Edificio", "IP", "Respuesta", "En este estado"],
    async datos() { return equiposActuales; },
    fila: (e) => [celdaEstado(e), `${escapar(e.nombre)}<small>${escapar(e.modelo)}</small>`, TIPOS[e.tipo] || e.tipo,
      escapar(e.edificio), e.ip, e.estado === "arriba" ? `${e.latencia_ms} ms` : "—", hace(e.cambio)],
    numericas: [5],
    texto: (e) => `${e.nombre} ${e.modelo} ${e.edificio} ${e.ip} ${e.tipo}`,
    orden: (a, b) => ({ caido: 0, pendiente: 1, arriba: 2 }[a.estado] - { caido: 0, pendiente: 1, arriba: 2 }[b.estado]),
  },
  dispositivos: {
    nota: "Equipos de la escuela que aparecieron en los registros del firewall en la última hora. En las redes del personal solo se vigilan amenazas, no su navegación.",
    columnas: ["Equipo", "Red", "Visto", "Registros", "Bloqueos", "Evasión", "Amenazas"],
    async datos() { return (await pedir("/seguridad/dispositivos")).dispositivos; },
    fila: (d) => {
      const personal = d.perfil !== "alumnos";
      const n = (v) => personal ? `<span class="privado">—</span>` : numero(v);
      return [escapar(quienEs(d.nombre, d.ip)), escapar(d.zona), hace(d.ultimo), numero(d.logs), n(d.bloqueos), n(d.evasion), numero(d.amenazas)];
    },
    numericas: [3, 4, 5, 6],
    texto: (d) => `${d.nombre} ${d.ip} ${d.zona}`,
  },
  sitios: {
    nota: "Sitios que el firewall bloqueó a los alumnos en la última hora, y amenazas en cualquier red.",
    columnas: ["Sitio", "Categoría", "Tipo", "Veces", "Equipos", "Redes", "Último"],
    async datos() { return (await pedir("/seguridad/bloqueos")).sitios; },
    fila: (x) => {
      const c = x.clase === "web" ? { nombre: "Bloqueo web", nivel: "media" } : CLASES[x.clase] || { nombre: x.clase, nivel: "baja" };
      return [escapar(x.sitio), escapar(x.categoria || "—"), `<span class="tipo-${c.nivel}">${c.nombre}</span>`,
        numero(x.veces), numero(x.equipos), escapar(x.zonas.join(", ")), hace(x.ultimo)];
    },
    numericas: [3, 4],
    texto: (x) => `${x.sitio} ${x.categoria} ${x.zonas.join(" ")}`,
  },
  apps: {
    nota: "Aplicaciones que el control de aplicaciones bloqueó a los alumnos en la última hora.",
    columnas: ["Aplicación", "Veces", "Redes"],
    async datos() { return (await pedir("/seguridad/bloqueos")).apps; },
    fila: (y) => [escapar(y.app), numero(y.veces), escapar(y.zonas.join(", "))],
    numericas: [1],
    texto: (y) => `${y.app} ${y.zonas.join(" ")}`,
  },
  registro: {
    nota: "Cada evento relevante de la última hora, del más reciente al más antiguo (hasta 300).",
    columnas: ["Hora", "Tipo", "Detalle", "Equipo", "Red"],
    async datos() { return (await pedir("/seguridad/eventos?limite=300")).eventos; },
    fila: (e) => {
      const c = CLASES[e.clase] || { nombre: e.clase, nivel: "baja" };
      const sitio = e.sitio && e.sitio !== e.detalle ? `<small>${escapar(e.sitio)}</small>` : "";
      const donde = e.zona === "Internet" ? (e.pais || "Internet") : e.zona;
      return [hora(e.hora), `<span class="tipo-${c.nivel}">${c.nombre}</span>`, escapar(ocultar(e.detalle || "—")) + sitio,
        escapar(quienEs(e.equipo, e.srcip)), escapar(donde)];
    },
    texto: (e) => `${e.detalle} ${e.sitio} ${e.equipo} ${e.srcip} ${e.zona} ${e.pais} ${(CLASES[e.clase] || {}).nombre}`,
  },
};

async function cargarExplorar(forzar = false) {
  if (!forzar && Date.now() - ultimoExplorar < 10000) return pintarTabla();   // se refresca cada 10 s
  ultimoExplorar = Date.now();
  try {
    const v = VISTAS[vista];
    filasExplorar = [...await v.datos()];
    if (v.orden) filasExplorar.sort(v.orden);
  } catch (error) {
    filasExplorar = [];
    console.error(error);
  }
  pintarTabla();
}

function pintarTabla() {
  const v = VISTAS[vista];
  const q = $("buscar").value.trim().toLowerCase();
  const filas = q ? filasExplorar.filter((f) => v.texto(f).toLowerCase().includes(q)) : filasExplorar;
  const nums = new Set(v.numericas || []);
  $("tabla").querySelector("thead").innerHTML =
    `<tr>${v.columnas.map((c, i) => `<th class="${nums.has(i) ? "num" : ""}">${c}</th>`).join("")}</tr>`;
  $("tabla").querySelector("tbody").innerHTML = filas.length
    ? filas.map((f) => `<tr>${v.fila(f).map((c, i) => `<td class="${nums.has(i) ? "num" : ""}">${c}</td>`).join("")}</tr>`).join("")
    : `<tr class="vacia"><td colspan="${v.columnas.length}">${q ? "Nada coincide con la búsqueda." : "Todavía no hay datos en la última hora."}</td></tr>`;
  $("explorar-nota").textContent = `${v.nota} ${q ? `${filas.length} de ${filasExplorar.length} resultados.` : `${filasExplorar.length} en total.`}`;
}

$("pestanas").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (!b) return;
  vista = b.dataset.vista;
  document.querySelectorAll("#pestanas button").forEach((x) => x.classList.toggle("activa", x === b));
  cargarExplorar(true);
});
$("buscar").addEventListener("input", pintarTabla);

// ---------- tema oscuro / claro (se guarda en este navegador) ----------
function pintarTema() {
  const oscuro = document.documentElement.dataset.tema !== "claro";
  $("tema-texto").textContent = oscuro ? "Modo claro" : "Modo oscuro";
}
$("tema").addEventListener("click", () => {
  const nuevo = document.documentElement.dataset.tema === "claro" ? "oscuro" : "claro";
  document.documentElement.dataset.tema = nuevo;
  try { localStorage.setItem("balam-tema", nuevo); } catch { /* sin almacenamiento */ }
  pintarTema();
});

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
    cargarExplorar();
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
  pintarTabla();
});

$("filtros").addEventListener("click", (ev) => {
  const b = ev.target.closest(".filtro");
  if (!b) return;
  filtro = b.dataset.cat;
  document.querySelectorAll(".filtro").forEach((x) => x.classList.toggle("activo", x === b));
  actualizar();
});

document.addEventListener("keydown", (ev) => {        // tecla D: mostrar/ocultar modo demostración
  if (ev.target.matches("input, textarea")) return;     // no al escribir en el buscador
  if (ev.key.toLowerCase() === "d" && !ev.metaKey && !ev.ctrlKey) $("demo").hidden = !$("demo").hidden;
});

$("demo").addEventListener("click", async (ev) => {
  const r = ev.target.closest("[data-resumen]");
  if (r) {
    r.disabled = true;
    try {
      await pedir("/resumen", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      $("demo-estado").textContent = "Resumen enviado. Revisa Telegram.";
    } catch { $("demo-estado").textContent = "No se pudo enviar el resumen."; }
    finally { r.disabled = false; }
    return;
  }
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

pintarTema();
pintarPrivacidad();
cargarServidor();
actualizar();
setInterval(actualizar, CADA_MS);
