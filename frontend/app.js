// Balam: panel de vigilancia. Consulta la API cada 3 segundos y dibuja el estado de la red.
const API = "/api";
const CADA_MS = 3000;
const SVG = "http://www.w3.org/2000/svg";

const CLASES = {
  "evasion":       { nombre: "Evasión con VPN o proxy", nivel: "alta" },
  "amenaza":       { nombre: "Amenaza bloqueada",       nivel: "alta" },
  "admin-fallido": { nombre: "Acceso fallido al admin", nivel: "alta" },
  "vpn-fallido":   { nombre: "Acceso fallido a la VPN", nivel: "media" },
  "web":           { nombre: "Sitios bloqueados",       nivel: "media" },
  "app":           { nombre: "Apps bloqueadas",         nivel: "baja" },
};

// Plano del campus: posición de cada edificio en el dibujo (x, y, ancho, alto)
const EDIFICIOS = {
  "Preescolar": [20, 20, 310, 200],
  "Primaria":   [350, 20, 310, 200],
  "Media":      [20, 240, 640, 160],
  "Gimnasio":   [680, 20, 300, 110],
  "Cafetería":  [680, 150, 140, 110],
  "Contenedor": [840, 150, 140, 110],
  "Otro":       [680, 280, 300, 120],
};
const NOMBRE_EDIFICIO = { "Otro": "Sin ubicar" };

let filtro = "todas";
let privado = leerPreferencia();
let vistas = new Set();
let primeraCarga = true;
let equiposActuales = [];
let firmaPlano = "";

const $ = (id) => document.getElementById(id);
const MOVIMIENTO_REDUCIDO = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------- utilidades ----------
function leerPreferencia() {
  try { return localStorage.getItem("balam-privado") === "1"; } catch { return false; }
}
function guardarPreferencia() {
  try { localStorage.setItem("balam-privado", privado ? "1" : "0"); } catch { /* sin almacenamiento */ }
}
function escapar(t) {
  return String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
// Privacidad: oculta nombres e IPs de los alumnos. Los equipos de IT (192.168.x.x) se dejan visibles.
function ocultar(texto) {
  let t = String(texto ?? "");
  if (!privado) return t;
  const infra = (ip) => ip.startsWith("192.168.");
  t = t.replace(/([A-Za-z0-9][A-Za-z0-9._-]*) \((\d+\.\d+)(\.\d+\.\d+)\)/g,
    (todo, nombre, red, resto) => infra(red + resto) ? todo : `un equipo (${red}.x.x)`);
  t = t.replace(/\b(\d+\.\d+)(\.\d+\.\d+)\b/g, (todo, red, resto) => infra(red + resto) ? todo : `${red}.x.x`);
  return t;
}
const hora = (e) => new Date(e * 1000).toLocaleTimeString("es-HN", { hour: "2-digit", minute: "2-digit", hour12: false });
function hace(e) {
  const s = Math.max(0, Date.now() / 1000 - e);
  if (s < 60) return "hace unos segundos";
  if (s < 3600) { const m = Math.floor(s / 60); return `hace ${m} minuto${m > 1 ? "s" : ""}`; }
  const h = Math.floor(s / 3600); return `hace ${h} hora${h > 1 ? "s" : ""}`;
}
const num = (n) => Number(n || 0).toLocaleString("es-HN");
const plural = (n, uno, varios) => `${num(n)} ${n === 1 ? uno : varios}`;

async function pedir(ruta, opciones) {
  const r = await fetch(API + ruta, opciones);
  if (!r.ok) throw new Error(`${ruta}: ${r.status}`);
  return r.json();
}

// ---------- veredicto ----------
function pintarVeredicto(equipos, alertas, seg) {
  const altas = alertas.activas.filter((a) => a.severidad === "alta").length;
  const total = alertas.activas.length;
  const h1 = $("veredicto");
  if (altas) { h1.className = "critico"; h1.textContent = `Atención: ${plural(altas, "alerta crítica", "alertas críticas")} en la red.`; }
  else if (total) { h1.className = "aviso"; h1.textContent = `${plural(total, "advertencia", "advertencias")}, nada crítico por ahora.`; }
  else { h1.className = ""; h1.textContent = "Todo en calma. La red responde y no hay amenazas."; }

  const c = equipos.conteo;
  const u = seg.ultima_hora;
  const ataques = u.amenaza + u["admin-fallido"] + u["vpn-fallido"];
  const partes = [`<b>${c.arriba} de ${equipos.total}</b> equipos responden`];
  partes.push(`<b>${num(u.evasion)}</b> intentos de evasión y <b>${num(ataques)}</b> amenazas o accesos fallidos en la última hora`);
  partes.push(`<b>${num(seg.logs_recibidos)}</b> registros del firewall leídos`);
  $("resumen").innerHTML = partes.join(", ") + ".";
}

// ---------- plano del campus ----------
function contorno(x, y, w, h) {
  return `M${x + 8},${y} H${x + w - 8} Q${x + w},${y} ${x + w},${y + 8} V${y + h - 8} Q${x + w},${y + h} ${x + w - 8},${y + h}
          H${x + 8} Q${x},${y + h} ${x},${y + h - 8} V${y + 8} Q${x},${y} ${x + 8},${y} Z`;
}
function nodo(tipo, attrs, padre) {
  const n = document.createElementNS(SVG, tipo);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (padre) padre.appendChild(n);
  return n;
}
function sigla(e) {
  return { firewall: "FW", servidor: "SV", switch: "SW" }[e.tipo] || "";
}
function estadoDe(e) {
  if (e.estado === "caido") return "caido";
  if (e.estado === "pendiente") return "pendiente";
  return e.latencia_ms > 150 ? "lento" : "arriba";
}

function pintarPlano(equipos) {
  equiposActuales = equipos.equipos;
  // Solo se redibuja si algún equipo cambió de estado (así no se reinician las animaciones)
  const firma = equipos.equipos.map(estadoDe).join(",");
  if (firma === firmaPlano) return;
  firmaPlano = firma;
  const plano = $("plano");
  plano.replaceChildren();
  const grupos = {};
  equipos.equipos.forEach((e, i) => { (grupos[e.edificio in EDIFICIOS ? e.edificio : "Otro"] ||= []).push({ ...e, i }); });

  for (const [nombre, [x, y, w, h]] of Object.entries(EDIFICIOS)) {
    const lista = (grupos[nombre] || []).sort((a, b) => (a.tipo === "ap") - (b.tipo === "ap"));
    if (!lista.length) continue;
    const caidos = lista.filter((e) => e.estado === "caido").length;
    const arriba = lista.filter((e) => e.estado === "arriba").length;
    const g = nodo("g", { class: "edif" + (caidos ? " con-fallas" : "") }, plano);
    nodo("path", { d: contorno(x, y, w, h), class: "edif-contorno" }, g);
    const chico = w < 250;
    nodo("text", { x: x + 20, y: y + 36, class: "edif-nombre" + (chico ? " chico" : "") }, g).textContent = NOMBRE_EDIFICIO[nombre] || nombre;
    if (!chico) {
      nodo("text", { x: x + w - 20, y: y + 36, "text-anchor": "end", class: "edif-cuenta" }, g)
        .textContent = caidos ? `${caidos} sin responder` : `${arriba} de ${lista.length} en línea`;
    }

    // equipos en filas: primero infraestructura (cuadrados), luego APs (círculos)
    const paso = 40, inicioX = x + 36, inicioY = y + 74;
    const porFila = Math.max(1, Math.floor((w - 50) / paso));
    lista.forEach((e, k) => {
      const cx = inicioX + (k % porFila) * paso;
      const cy = inicioY + Math.floor(k / porFila) * paso;
      const est = estadoDe(e);
      const infra = e.tipo !== "ap";
      const d = nodo("g", { class: `disp ${est}${infra ? " infra" : ""}`, tabindex: 0, "data-i": e.i,
        role: "button", "aria-label": `${e.nombre}, ${est === "caido" ? "sin respuesta" : est}` }, g);
      if (est === "caido") {                      // anillo que late donde está el equipo caído
        const anillo = nodo("circle", { cx, cy, r: 15, class: "latido" }, d);
        if (!MOVIMIENTO_REDUCIDO) {
          nodo("animate", { attributeName: "r", from: 15, to: 34, dur: "1.8s", repeatCount: "indefinite" }, anillo);
          nodo("animate", { attributeName: "opacity", from: 0.9, to: 0, dur: "1.8s", repeatCount: "indefinite" }, anillo);
        }
      }
      if (infra) nodo("rect", { x: cx - 14, y: cy - 14, width: 28, height: 28, class: "forma" }, d);
      else nodo("circle", { cx, cy, r: 12, class: "forma" }, d);
      if (infra) nodo("text", { x: cx, y: cy + 1, class: "sigla" }, d).textContent = sigla(e);
    });
  }
}

function mostrarEquipo(i) {
  const e = equiposActuales[i];
  if (!e) return;
  const est = estadoDe(e);
  const texto = {
    arriba: `responde en ${e.latencia_ms} ms`,
    lento: `responde lento: ${e.latencia_ms} ms`,
    caido: "no responde al ping",
    pendiente: "revisando…",
  }[est];
  $("ficha").innerHTML = `<b>${escapar(e.nombre)}</b>, ${escapar(e.modelo)} en ${escapar(e.ip)}. Ahora ${texto}, ${hace(e.cambio)} en este estado.`;
}

// ---------- avisos ----------
function pintarAvisos(alertas) {
  const lista = alertas.activas
    .filter((a) => filtro === "todas" || a.categoria === filtro)
    .sort((a, b) => (a.severidad === b.severidad ? b.desde - a.desde : a.severidad === "alta" ? -1 : 1));
  const ol = $("alertas");
  if (!lista.length) {
    ol.innerHTML = `<li class="calma"><strong>Sin novedades.</strong>Balam sigue vigilando; aquí aparecerá cualquier cosa que necesite tu atención.</li>`;
  } else {
    ol.innerHTML = lista.map((a) => {
      const nueva = !primeraCarga && !vistas.has(a.id) ? " nuevo" : "";
      return `<li class="aviso ${a.severidad}${nueva}">
        <span class="aviso-marca" aria-hidden="true"></span>
        <h3>${escapar(ocultar(a.titulo.replace(" · ", " en ")))} <span class="cuando">${hace(a.desde)}</span></h3>
        <p>${escapar(ocultar(a.mensaje))}</p>
      </li>`;
    }).join("");
  }
  alertas.activas.forEach((a) => vistas.add(a.id));
}

// ---------- firewall ----------
function pintarFirewall(seg) {
  const u = seg.ultima_hora;
  const max = Math.max(1, ...Object.values(u));
  $("barras").innerHTML = Object.entries(CLASES).map(([k, c]) => `
    <div class="fila-barra">
      <span>${c.nombre}</span>
      <div class="pista"><div class="relleno ${c.nivel}" style="width:${(u[k] / max) * 100}%"></div></div>
      <span class="cifra">${num(u[k])}</span>
    </div>`).join("");

  const ult = seg.ultimo_log_hace;
  $("nota-logs").textContent = ult === null
    ? "Esperando registros del FortiGate."
    : `Registros que llegan del FortiGate en tiempo real. El último llegó hace ${ult < 2 ? "un instante" : Math.round(ult) + " segundos"}.`;

  $("top").innerHTML = seg.top_equipos.length
    ? seg.top_equipos.map((t) => `<li>
        <span>${escapar(ocultar(t.equipo ? `${t.equipo} (${t.ip})` : t.ip))}<small>${escapar(t.zona)}</small></span>
        <span class="cifra">${num(t.bloqueos)}</span></li>`).join("")
    : `<li class="calma">Nadie ha insistido en la última hora.</li>`;

  // Agrupa eventos repetidos (mismo tipo, detalle y equipo) para no llenar la lista
  const grupos = [];
  for (const e of seg.ultimos) {
    const clave = `${e.clase}|${e.detalle}|${e.srcip}`;
    const g = grupos.find((x) => x.clave === clave);
    if (g) g.veces++; else grupos.push({ ...e, clave, veces: 1 });
  }
  $("eventos").innerHTML = grupos.length
    ? grupos.map((e) => {
        const c = CLASES[e.clase] || { nombre: e.clase, nivel: "baja" };
        const quien = e.equipo ? `${e.equipo} (${e.srcip})` : e.srcip;
        const donde = e.zona === "Internet" ? `desde ${e.pais || "internet"}` : `en ${e.zona}`;
        const veces = e.veces > 1 ? ` <span class="veces">${e.veces} veces</span>` : "";
        return `<li><time>${hora(e.hora)}</time>
          <span><span class="que ${c.nivel}">${c.nombre}</span>: ${escapar(ocultar(e.detalle || "sin detalle"))}${veces}
          <small>${escapar(ocultar(quien))} ${escapar(donde)}</small></span></li>`;
      }).join("")
    : `<li class="calma">Sin evasiones, amenazas ni accesos fallidos recientes.</li>`;
}

function pintarBitacora(alertas) {
  const h = alertas.historial.slice(-14).reverse();
  $("historial").innerHTML = h.length
    ? h.map((x) => {
        const resuelta = x.evento === "resuelta";
        return `<li class="${resuelta ? "resuelta" : x.severidad}"><time>${hora(x.hora)}</time>
          <span class="verbo">${resuelta ? "Se resolvió" : "Detectó"}:</span> ${escapar(ocultar(x.titulo.replace(" · ", " en ")))}</li>`;
      }).join("")
    : `<li>Aún no hay movimientos.</li>`;
}

// ---------- explorar: tablas de detalle ----------
let vista = "red";
let filasExplorar = [];
let ultimoExplorar = 0;
const TIPOS = { red: "Equipo de red", ap: "Punto de acceso", firewall: "Firewall", servidor: "Servidor", switch: "Switch" };
const quienEs = (nombre, ip) => ocultar(nombre ? `${nombre} (${ip})` : ip);

function celdaEstado(e) {
  const est = estadoDe(e);
  const texto = { arriba: "En línea", lento: "Lento", caido: "Sin respuesta", pendiente: "Revisando" }[est];
  return `<span class="estado ${est === "arriba" ? "" : est}">${texto}</span>`;
}

// Cada vista dice de dónde vienen los datos, sus columnas y cómo se dibuja cada fila
const VISTAS = {
  red: {
    nota: "Todos los equipos que Balam revisa con ping cada 20 segundos.",
    columnas: ["Estado", "Equipo", "Tipo", "Edificio", "IP", "Respuesta", "En este estado"],
    async datos() { return equiposActuales; },
    fila: (e) => [celdaEstado(e), `${escapar(e.nombre)}<small>${escapar(e.modelo)}</small>`, TIPOS[e.tipo] || e.tipo,
      escapar(e.edificio), e.ip, e.estado === "arriba" ? `${e.latencia_ms} ms` : "—", hace(e.cambio)],
    texto: (e) => `${e.nombre} ${e.modelo} ${e.edificio} ${e.ip} ${e.tipo}`,
    orden: (a, b) => ({ caido: 0, pendiente: 1, arriba: 2 }[a.estado] - { caido: 0, pendiente: 1, arriba: 2 }[b.estado]),
  },
  dispositivos: {
    nota: "Equipos de la escuela que aparecieron en los registros del firewall en la última hora. En las redes del personal solo se vigilan amenazas, no su navegación.",
    columnas: ["Equipo", "Red", "Visto", "Registros", "Bloqueos", "Evasión", "Amenazas"],
    async datos() { return (await pedir("/seguridad/dispositivos")).dispositivos; },
    fila: (d) => {
      const personal = d.perfil !== "alumnos";
      const n = (v) => personal ? `<span class="privado">—</span>` : num(v);
      return [escapar(quienEs(d.nombre, d.ip)), escapar(d.zona), hace(d.ultimo), num(d.logs), n(d.bloqueos), n(d.evasion), num(d.amenazas)];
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
        num(x.veces), num(x.equipos), escapar(x.zonas.join(", ")), hace(x.ultimo)];
    },
    numericas: [3, 4],
    texto: (x) => `${x.sitio} ${x.categoria} ${x.zonas.join(" ")}`,
  },
  apps: {
    nota: "Aplicaciones que el control de aplicaciones bloqueó a los alumnos en la última hora.",
    columnas: ["Aplicación", "Veces", "Redes"],
    async datos() { return (await pedir("/seguridad/bloqueos")).apps; },
    fila: (y) => [escapar(y.app), num(y.veces), escapar(y.zonas.join(", "))],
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
  const num_ = new Set(v.numericas || []);
  $("tabla").querySelector("thead").innerHTML =
    `<tr>${v.columnas.map((c, i) => `<th class="${num_.has(i) ? "num" : ""}">${c}</th>`).join("")}</tr>`;
  $("tabla").querySelector("tbody").innerHTML = filas.length
    ? filas.map((f) => `<tr>${v.fila(f).map((c, i) => `<td class="${num_.has(i) ? "num" : ""}">${c}</td>`).join("")}</tr>`).join("")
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

// ---------- ciclo principal ----------
async function actualizar() {
  try {
    const [equipos, alertas, seg] = await Promise.all([pedir("/equipos"), pedir("/alertas"), pedir("/seguridad")]);
    pintarVeredicto(equipos, alertas, seg);
    pintarPlano(equipos);
    pintarAvisos(alertas);
    pintarFirewall(seg);
    pintarBitacora(alertas);
    cargarExplorar();
    $("conexion").className = "conexion ok";
    $("conexion").setAttribute("aria-label", "Conectado al servidor");
    primeraCarga = false;
  } catch (error) {
    $("conexion").className = "conexion error";
    $("conexion").setAttribute("aria-label", "Sin conexión con el servidor");
    $("veredicto").className = "critico";
    $("veredicto").textContent = "No hay conexión con el servidor de Balam.";
    $("resumen").textContent = "Revisa que el servicio esté activo con: systemctl status sentinelos";
    console.error(error);
  }
}

async function cargarServidor() {
  try {
    const s = await pedir("/sistema");
    $("servidor").textContent = `Servidor ${s.host}, ${s.distribucion}, Python ${s.python}.`;
  } catch { /* opcional */ }
}

// Tema claro u oscuro: se guarda en este navegador
function pintarTema() {
  const oscuro = document.documentElement.dataset.tema === "oscuro";
  $("tema-texto").textContent = oscuro ? "Modo claro" : "Modo oscuro";
  $("tema").setAttribute("aria-label", oscuro ? "Cambiar a modo claro" : "Cambiar a modo oscuro");
}
$("tema").addEventListener("click", () => {
  const nuevo = document.documentElement.dataset.tema === "oscuro" ? "claro" : "oscuro";
  document.documentElement.dataset.tema = nuevo;
  try { localStorage.setItem("balam-tema", nuevo); } catch { /* sin almacenamiento */ }
  pintarTema();
});

function pintarPrivacidad() {
  $("privacidad").setAttribute("aria-pressed", String(privado));
  $("privacidad-texto").textContent = privado ? "Identidades ocultas" : "Identidades visibles";
}

// ---------- interacción ----------
$("plano").addEventListener("mouseover", (ev) => { const d = ev.target.closest(".disp"); if (d) mostrarEquipo(d.dataset.i); });
$("plano").addEventListener("focusin", (ev) => { const d = ev.target.closest(".disp"); if (d) mostrarEquipo(d.dataset.i); });
$("plano").addEventListener("click", (ev) => { const d = ev.target.closest(".disp"); if (d) mostrarEquipo(d.dataset.i); });

$("privacidad").addEventListener("click", () => { privado = !privado; guardarPreferencia(); pintarPrivacidad(); actualizar(); pintarTabla(); });

$("filtros").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (!b) return;
  filtro = b.dataset.cat;
  document.querySelectorAll("#filtros button").forEach((x) => x.classList.toggle("activo", x === b));
  actualizar();
});

document.addEventListener("keydown", (ev) => {      // tecla D: mostrar u ocultar el modo demostración
  if (ev.target.matches("input, textarea")) return;   // no al escribir en el buscador
  if (ev.key.toLowerCase() === "d" && !ev.metaKey && !ev.ctrlKey && !ev.altKey) $("demo").hidden = !$("demo").hidden;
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
    await pedir("/seguridad/simular", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tipo: b.dataset.sim }) });
    await actualizar();
  } finally { b.disabled = false; }
});

setInterval(() => { $("reloj").textContent = new Date().toLocaleTimeString("es-HN", { hour: "2-digit", minute: "2-digit", hour12: false }); }, 1000);

pintarTema();
pintarPrivacidad();
cargarServidor();
actualizar();
setInterval(actualizar, CADA_MS);
