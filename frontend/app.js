// SentinelOS - frontend (JavaScript puro, sin frameworks)
// Cada 1.5 segundos le pide los datos a la API (/api/...) y vuelve a dibujar cada panel.

const API = "/api";
const COLORES = ["#539bf5", "#a371f7", "#3fb8af", "#e0a43b", "#db61a2", "#6cb6ff", "#8ddb8c", "#f69d50", "#dcbdfb", "#96d0ff", "#c69026", "#46954a"];
const UMBRAL_LIBRE = 10;   // mismos umbrales que sentinel/alertas.py
const UMBRAL_FRAG = 50;

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Cada PID o archivo recibe siempre el mismo color
function colorDe(clave) {
  let h = 0;
  for (const c of String(clave)) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return COLORES[h % COLORES.length];
}

// Hace una petición a la API y devuelve el JSON (o lanza el mensaje de error)
async function api(metodo, ruta, cuerpo) {
  const opciones = { method: metodo, headers: { "Content-Type": "application/json" } };
  if (cuerpo !== undefined) opciones.body = JSON.stringify(cuerpo);
  const r = await fetch(API + ruta, opciones);
  const datos = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(datos.error || `Error ${r.status}`);
  return datos;
}

let temporizadorAviso;
function aviso(texto, esError = false) {
  const el = $("#aviso");
  el.textContent = texto;
  el.className = "aviso visible" + (esError ? " error" : "");
  clearTimeout(temporizadorAviso);
  temporizadorAviso = setTimeout(() => (el.className = "aviso"), 3500);
}

// Ejecuta una acción, muestra el resultado y refresca la pantalla
async function accion(fn, mensajeOk) {
  try {
    await fn();
    if (mensajeOk) aviso(mensajeOk);
  } catch (e) {
    aviso(e.message, true);
  }
  refrescar();
}

function datosForm(form) {
  const datos = {};
  for (const [k, v] of new FormData(form).entries()) if (v !== "") datos[k] = v;
  return datos;
}

// ============================ PROCESOS ============================
function pintarProcesos({ procesos, conteo }) {
  $("#conteo-estados").innerHTML = Object.entries(conteo)
    .filter(([, n]) => n > 0)
    .map(([e, n]) => `<span class="estado e-${e}">${e}: ${n}</span>`).join("");
  const tbody = $("#tabla-procesos");
  if (!procesos.length) {
    tbody.innerHTML = `<tr><td colspan="10" class="vacio">Sin procesos. Cree uno o presione «Cargar demo».</td></tr>`;
    return;
  }
  const ahora = Date.now() / 1000;
  tbody.innerHTML = procesos.map((p) => {
    const segundos = ahora - (p.bloqueado_desde ?? p.cambio_estado);
    const sospechoso = p.estado === "Sospechoso";
    const botones = [
      p.estado === "Listo" ? `<button class="btn btn-sec btn-mini" data-pid="${p.pid}" data-acc="bloquear">Bloquear E/S</button>` : "",
      ["Bloqueado", "Sospechoso"].includes(p.estado) ? `<button class="btn btn-sec btn-mini" data-pid="${p.pid}" data-acc="desbloquear">Desbloquear</button>` : "",
      p.estado !== "Terminado" ? `<button class="btn btn-peligro btn-mini" data-pid="${p.pid}" data-acc="terminar">Kill</button>` : "",
    ].join("");
    return `<tr class="${sospechoso ? "sospechoso" : ""}">
      <td><b style="color:${colorDe(p.pid)}">${p.pid}</b></td>
      <td>${esc(p.nombre)}${sospechoso ? " ⚠️" : ""}</td>
      <td>${p.prioridad}</td><td>${p.rafaga}</td><td>${p.restante}</td><td>${p.llegada}</td>
      <td>${p.memoria_kb ? p.memoria_kb + " KB" : "—"}</td>
      <td><span class="estado e-${p.estado}">${p.estado}</span></td>
      <td>${Math.max(0, Math.round(segundos))} s</td>
      <td class="acciones-celda">${botones}</td></tr>`;
  }).join("");
}

$("#tabla-procesos").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-acc]");
  if (!b) return;
  accion(() => api("POST", `/procesos/${b.dataset.pid}/${b.dataset.acc}`), `PID ${b.dataset.pid}: ${b.dataset.acc}`);
});

$("#form-proceso").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target;
  accion(async () => {
    const p = await api("POST", "/procesos", datosForm(form));
    form.pid.value = "";
    form.nombre.value = "";
    aviso(`Proceso ${p.pid} creado → ${p.estado}`);
  });
});

// ============================ PLANIFICACIÓN ============================
function pintarPlan({ ultima }) {
  if (!ultima) return;
  const estado = $("#plan-estado");
  estado.textContent = ultima.algoritmo === "RR" ? `Round Robin · q = ${ultima.quantum}` : "FCFS";
  estado.className = "pildora ok";
  const total = ultima.gantt.length ? ultima.gantt.at(-1).fin : 1;
  const gantt = ultima.gantt.map((s) => {
    const ancho = ((s.fin - s.inicio) / total) * 100;
    const fondo = s.pid === null ? "" : `background:${colorDe(s.pid)}`;
    return `<div class="${s.pid === null ? "ocioso" : ""}" style="width:${ancho}%;${fondo}" title="${s.pid ?? "CPU ociosa"}: ${s.inicio}→${s.fin}">${s.pid ?? "ocio"}</div>`;
  }).join("");
  const marcas = [...new Set([0, ...ultima.gantt.map((s) => s.fin)])]
    .map((t) => `<span style="left:${(t / total) * 100}%">${t}</span>`).join("");
  const filas = ultima.resultados.map((r) => `<tr><td><b style="color:${colorDe(r.pid)}">${r.pid}</b></td><td>${esc(r.nombre)}</td><td>${r.llegada}</td><td>${r.rafaga}</td><td>${r.termina}</td><td>${r.espera}</td><td>${r.retorno}</td></tr>`).join("");
  $("#plan-resultado").innerHTML = `
    <div class="orden">Orden de uso de la CPU: <b>${ultima.orden.join(" → ")}</b></div>
    <div class="gantt">${gantt}</div>
    <div class="gantt-escala">${marcas}</div>
    <div class="tabla-scroll"><table>
      <thead><tr><th>PID</th><th>Nombre</th><th>Llegada</th><th>Ráfaga</th><th>Termina</th><th>Espera</th><th>Retorno</th></tr></thead>
      <tbody>${filas}</tbody></table></div>
    <div class="promedios">
      <div class="stat"><b>${ultima.promedio_espera}</b><span>Espera promedio</span></div>
      <div class="stat"><b>${ultima.promedio_retorno}</b><span>Retorno promedio</span></div>
      <div class="stat"><b>${total}</b><span>Tiempo total</span></div>
    </div>
    <p><small>Retorno = termina − llegada · Espera = retorno − ráfaga</small></p>`;
}

$("#form-plan").addEventListener("submit", (e) => {
  e.preventDefault();
  accion(() => api("POST", "/planificar", datosForm(e.target)), "Planificación ejecutada");
});
$("#form-plan").algoritmo.addEventListener("change", (e) => {
  $("#campo-quantum").style.display = e.target.value === "RR" ? "" : "none";
});
$("#campo-quantum").style.display = "none";

// ============================ MEMORIA ============================
function pintarMemoria(m) {
  const st = m.estadisticas;
  $("#mem-algoritmo").textContent = `(${m.algoritmo_nombre})`;
  $("#sel-algoritmo-mem").value = m.algoritmo;
  $("#mem-barra").innerHTML = m.bloques.map((b) => {
    const ancho = (b.tamano / st.total_kb) * 100;
    const fuga = typeof b.pid === "number" && (b.estado_proceso === null || b.estado_proceso === "Terminado");
    if (b.libre) return `<div class="libre" style="width:${ancho}%" title="Libre ${b.tamano} KB">${ancho > 6 ? "libre<br>" + b.tamano + " KB" : ""}</div>`;
    if (b.pid === "SO") return `<div class="so" style="width:${ancho}%" title="Sistema operativo">SO<br>${b.tamano} KB</div>`;
    return `<div class="${fuga ? "fuga" : ""}" style="width:${ancho}%;background:${colorDe(b.pid)}" title="PID ${b.pid} ${esc(b.nombre)} – ${b.tamano} KB">${ancho > 5 ? `PID ${b.pid}<br>${b.tamano} KB` : ""}</div>`;
  }).join("");
  $("#mem-escala").innerHTML = `<span style="left:0">0 KB</span><span style="left:50%">${st.total_kb / 2} KB</span><span style="left:100%">${st.total_kb} KB</span>`;
  const libreMal = st.porcentaje_libre < UMBRAL_LIBRE;
  const fragMal = st.huecos >= 3 && st.fragmentacion_externa > UMBRAL_FRAG;
  $("#mem-stats").innerHTML = `
    <div class="stat"><b>${st.usado_kb} KB</b><span>Usado</span></div>
    <div class="stat ${libreMal ? "mal" : ""}"><b>${st.libre_kb} KB</b><span>Libre (${st.porcentaje_libre}%)</span></div>
    <div class="stat"><b>${st.huecos}</b><span>Huecos libres</span></div>
    <div class="stat"><b>${st.mayor_hueco_kb} KB</b><span>Mayor hueco</span></div>
    <div class="stat ${fragMal ? "mal" : ""}"><b>${st.fragmentacion_externa}%</b><span>Fragmentación externa</span></div>`;
  $("#tabla-memoria").innerHTML = m.bloques.map((b) => {
    const quien = b.libre ? `<span style="color:var(--verde)">Libre</span>` : b.pid === "SO" ? "Sistema operativo" : `PID ${b.pid} (${esc(b.nombre)})`;
    const est = b.estado_proceso === undefined ? "—" : b.estado_proceso === null ? `<span class="estado e-Sospechoso">No existe</span>` : `<span class="estado e-${b.estado_proceso}">${b.estado_proceso}</span>`;
    return `<tr><td>${b.inicio}</td><td>${b.inicio + b.tamano - 1}</td><td>${b.tamano} KB</td><td>${quien}</td><td>${est}</td></tr>`;
  }).join("");
}

let tamanoComparacion = null;
async function pintarComparacion() {
  if (!tamanoComparacion) return;
  const m = await api("GET", `/memoria?tamano=${tamanoComparacion}`);
  const c = m.comparacion;
  const txt = (x) => (typeof x === "object" ? `hueco en <b>${x.inicio} KB</b> de ${x.tamano_hueco} KB (sobran ${x.sobrante} KB)` : `<span style="color:var(--rojo)">no cabe</span>`);
  $("#mem-comparacion").innerHTML = `<div class="comparacion">Proceso de <b>${c.tamano_kb} KB</b> → Primer Ajuste: ${txt(c.primer)} · Mejor Ajuste: ${txt(c.mejor)}</div>`;
}

$("#sel-algoritmo-mem").addEventListener("change", (e) =>
  accion(() => api("POST", "/memoria/algoritmo", { algoritmo: e.target.value }), "Algoritmo de memoria cambiado"));
$("#form-mem-liberar").addEventListener("submit", (e) => {
  e.preventDefault();
  accion(() => api("POST", "/memoria/liberar", datosForm(e.target)), "Memoria liberada");
});
$("#form-mem-comparar").addEventListener("submit", (e) => {
  e.preventDefault();
  tamanoComparacion = Number(e.target.tamano.value) || null;
  pintarComparacion().catch((err) => aviso(err.message, true));
});

// ============================ ARCHIVOS (FAT) ============================
let archivoResaltado = null;
function pintarArchivos(d) {
  $("#fat-resumen").textContent = `${d.total_bloques} bloques de ${d.tam_bloque} B · ${d.bloques_libres} libres · ${d.archivos.length} archivo(s)`;
  const lista = $("#lista-archivos");
  if (!d.archivos.length) lista.innerHTML = `<p class="vacio">No hay archivos.</p>`;
  else lista.innerHTML = d.archivos.map((a) => {
    const danado = a.estado !== "OK";
    const col = colorDe(a.nombre);
    let cadena = a.cadena.map((b, i) => {
      const repetido = a.estado === "BUCLE" && i === a.cadena.length - 1;
      return `<span class="b" style="background:${repetido ? "var(--rojo)" : col}">${b}</span>`;
    }).join(`<span class="flecha">→</span>`);
    if (a.estado === "OK") cadena += `<span class="flecha">→</span><span class="b" style="background:var(--gris)">EOF</span>`;
    if (a.estado === "BUCLE") cadena += `<span class="err">↺ bucle</span>`;
    if (a.estado === "ROTA") cadena += `<span class="flecha">→</span><span class="err">✗ enlace roto</span>`;
    const n = esc(a.nombre);
    return `<div class="archivo ${danado ? "danado" : ""}" data-archivo="${n}">
      <div>
        <b>${n}</b> <small>inicio: bloque ${a.inicio} · ${a.bloques} bloques · ${a.tamano_bytes} B</small>
        <span class="estado ${danado ? "e-Sospechoso" : "e-Ejecución"}">${a.estado}</span>
        <div class="cadena">${cadena}</div>
        ${a.detalle ? `<div class="detalle">${esc(a.detalle)}</div>` : ""}
      </div>
      <div class="botones">
        ${!danado ? `<button class="btn btn-sec btn-mini" data-op="corromper" data-tipo="bucle" data-n="${n}">Simular bucle</button>
        <button class="btn btn-sec btn-mini" data-op="corromper" data-tipo="rota" data-n="${n}">Simular cadena rota</button>` :
        `<button class="btn btn-mini" data-op="reparar" data-n="${n}">Reparar</button>`}
        <button class="btn btn-peligro btn-mini" data-op="eliminar" data-n="${n}">Eliminar</button>
      </div></div>`;
  }).join("");

  const huerfanos = new Set(d.huerfanos);
  const resaltados = new Set(archivoResaltado ? (d.archivos.find((a) => a.nombre === archivoResaltado)?.cadena || []) : []);
  $("#fat-rejilla").innerHTML = d.fat.map((c) => {
    let clase = "celda", estilo = "";
    if (c.texto === "SO") clase += " so";
    else if (huerfanos.has(c.bloque)) clase += " huerfano";
    else if (c.archivo) { clase += " ocupada"; estilo = `background:${colorDe(c.archivo)}`; }
    if (resaltados.has(c.bloque)) clase += " resaltada";
    const titulo = c.archivo ? `Bloque ${c.bloque} de ${c.archivo}` : huerfanos.has(c.bloque) ? `Bloque ${c.bloque} huérfano` : `Bloque ${c.bloque}`;
    const valor = c.texto === "libre" ? "·" : c.texto;
    return `<div class="${clase}" style="${estilo}" title="${esc(titulo)}"><span class="n">${c.bloque}</span>${valor}</div>`;
  }).join("");
}

$("#lista-archivos").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-op]");
  if (!b) {   // clic en la tarjeta: resalta los bloques de ese archivo en la FAT
    const tarjeta = e.target.closest("[data-archivo]");
    if (tarjeta) { archivoResaltado = archivoResaltado === tarjeta.dataset.archivo ? null : tarjeta.dataset.archivo; refrescar(); }
    return;
  }
  const nombre = b.dataset.n;
  accion(() => api("POST", `/archivos/${b.dataset.op}`, { nombre, tipo: b.dataset.tipo }), `${b.dataset.op}: ${nombre}`);
});
$("#form-archivo").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target;
  accion(async () => { await api("POST", "/archivos", datosForm(form)); form.nombre.value = ""; }, "Archivo creado");
});
$("#btn-fsck").addEventListener("click", () => accion(async () => {
  const r = await api("POST", "/archivos/fsck");
  aviso(`fsck: ${r.archivos_reparados.length} archivo(s) reparados, ${r.huerfanos_liberados.length} bloque(s) huérfanos liberados`);
}));

// ============================ ALERTAS ============================
function pintarAlertas(d) {
  const total = $("#alertas-total");
  total.textContent = d.total;
  total.className = "contador" + (d.total ? " hay" : "");
  $("#alertas-umbrales").textContent = `Umbral bloqueo: ${d.umbral_bloqueo_seg} s`;
  $("#lista-alertas").innerHTML = d.activas.length
    ? d.activas.map((a) => `<li class="alerta ${a.severidad}">
        <div class="titulo"><span>${a.severidad === "alta" ? "🔴" : "🟠"} ${esc(a.titulo)}</span><span class="cat">${a.categoria}</span></div>
        <p>${esc(a.mensaje)}</p></li>`).join("")
    : `<li class="sin-alertas">✓ Todo en orden. No se detectan anomalías.</li>`;
  $("#historial-alertas").innerHTML = d.historial.map((h) => {
    const hora = new Date(h.hora * 1000).toLocaleTimeString();
    return `<li>${hora} · <span class="${h.evento === "detectada" ? "det" : "res"}">${h.evento}</span> · ${esc(h.titulo)}</li>`;
  }).join("") || "<li>Sin eventos</li>";
}

// ============================ GENERAL ============================
$("#btn-demo").addEventListener("click", () => accion(() => api("POST", "/demo"), "Escenario de demostración cargado"));
$("#btn-reiniciar").addEventListener("click", () => {
  if (confirm("¿Borrar todos los procesos, memoria y archivos simulados?")) accion(() => api("POST", "/reiniciar"), "Sistema reiniciado");
});

async function cargarInfoSistema() {
  try {
    const s = await api("GET", "/sistema");
    $("#info-sistema").textContent = `${s.distribucion} · kernel ${s.kernel} · host ${s.host} · Python ${s.python}`;
  } catch {
    $("#info-sistema").textContent = "Monitor de procesos, memoria y archivos simulados";
  }
}

let refrescando = false;
async function refrescar() {
  if (refrescando) return;
  refrescando = true;
  const con = $("#conexion");
  try {
    const [procesos, plan, memoria, archivos, alertas] = await Promise.all([
      api("GET", "/procesos"), api("GET", "/planificar"), api("GET", "/memoria"), api("GET", "/archivos"), api("GET", "/alertas"),
    ]);
    pintarProcesos(procesos);
    pintarPlan(plan);
    pintarMemoria(memoria);
    pintarComparacion().catch(() => {});
    pintarArchivos(archivos);
    pintarAlertas(alertas);
    con.textContent = "● En línea";
    con.className = "pildora ok";
  } catch (e) {
    con.textContent = "● Sin conexión";
    con.className = "pildora mal";
  } finally {
    refrescando = false;
  }
}

cargarInfoSistema();
refrescar();
setInterval(refrescar, 1500);
