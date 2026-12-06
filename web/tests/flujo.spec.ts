import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const origen = "http://127.0.0.1:8765";
const encabezados = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "content-type",
};
const textoRevisado = "Hay un taller de huertos. Lleva tu DNI.";
const espanol = ["Hay un taller donde puedes aprender a cultivar un huerto.", "Si quieres ir al taller, lleva tu DNI."];
const quechua = ["Tarpuy yachachikuy kanqa.", "DNIykita apay."];

function wavDePrueba() {
  const audio = Buffer.alloc(44 + 6400);
  audio.write("RIFF", 0);
  audio.writeUInt32LE(audio.length - 8, 4);
  audio.write("WAVEfmt ", 8);
  audio.writeUInt32LE(16, 16);
  audio.writeUInt16LE(1, 20);
  audio.writeUInt16LE(1, 22);
  audio.writeUInt32LE(16000, 24);
  audio.writeUInt32LE(32000, 28);
  audio.writeUInt16LE(2, 32);
  audio.writeUInt16LE(16, 34);
  audio.write("data", 36);
  audio.writeUInt32LE(audio.length - 44, 40);
  return audio;
}

test("revisa el documento, recupera la traducción y descarga el audio", async ({ page }, datos) => {
  await page.addInitScript(() => {
    // Esta prueba comprueba la primera sección; el avance por ended se prueba
    // por separado, sin que el WAV corto termine durante la captura.
    HTMLMediaElement.prototype.play = () => Promise.resolve();
  });
  let traducciones = 0;
  await page.route(origen + "/**", async (ruta) => {
    const solicitud = ruta.request();
    const path = new URL(solicitud.url()).pathname;
    if (solicitud.method() === "OPTIONS") return ruta.fulfill({ status: 204, headers: encabezados });
    if (path === "/health") return ruta.fulfill({ headers: encabezados, json: { proveedor: "Groq", llm_configurado: true } });
    if (path === "/api/extraer") {
      expect(solicitud.postData()).toContain("Convocatoria ficticia");
      return ruta.fulfill({ headers: encabezados, json: {
        bloques: [{ id: "documento", etiqueta: "Documento", texto: "Taller de huertos. Lleva tu DNI." }], avisos: [],
      } });
    }
    if (path === "/api/explicar") {
      expect(solicitud.postDataJSON()).toEqual({
        consentimiento: true, bloques: [{ id: "documento", texto: textoRevisado }],
      });
      return ruta.fulfill({ headers: encabezados, json: { secciones: [
        { tipo: "resumen", texto: espanol[0], fuente: { bloque_id: "documento", cita: "Hay un taller de huertos." } },
        { tipo: "paso", texto: espanol[1], fuente: { bloque_id: "documento", cita: "Lleva tu DNI." } },
      ] } });
    }
    if (path === "/api/traducir") {
      // E4 envía únicamente la sección activa y conserva el contrato de lista.
      expect(solicitud.postDataJSON()).toEqual({ secciones: [espanol[0]] });
      if (!traducciones++) return ruta.fulfill({ status: 503, headers: encabezados, json: { error: "Intenta de nuevo." } });
      return ruta.fulfill({ headers: encabezados, json: { secciones: [quechua[0]] } });
    }
    if (path === "/api/audio") {
      expect(solicitud.postDataJSON()).toEqual({ secciones: await page.locator(".lectura[lang=quy] > p").allTextContents() });
      return ruta.fulfill({ headers: encabezados, contentType: "audio/wav", body: wavDePrueba() });
    }
    return ruta.abort();
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Entiende lo que dice tu documento." })).toBeVisible();
  await page.screenshot({ path: datos.outputPath("inicio.png"), fullPage: true });
  await page.getByRole("button", { name: "Probar con un documento de ejemplo" }).click();
  const generar = page.getByRole("button", { name: "Generar explicación" });
  const permiso = page.getByRole("checkbox", { name: /Groq/ });
  await expect(generar).toBeDisabled();
  await permiso.check();
  await page.getByRole("textbox", { name: "Documento" }).fill(textoRevisado);
  await expect(permiso).not.toBeChecked();
  await permiso.check();
  await generar.click();
  await expect(page.getByRole("alert")).toHaveText("Intenta de nuevo.");
  await expect(page.locator(".lectura[lang=es] > p")).toHaveText([espanol[0]]);
  await page.getByRole("button", { name: "Reintentar traducción" }).click();
  await expect(page.locator(".lectura[lang=quy] > p")).toHaveText([quechua[0]]);
  const fuentes = page.locator("details.fuentes");
  await expect(fuentes).not.toHaveAttribute("open");
  await fuentes.locator("summary").click();
  await expect(fuentes.getByText(espanol[0], { exact: true })).toBeVisible();
  await expect(fuentes.getByText(espanol[1], { exact: true })).toHaveCount(0);
  await expect(fuentes.locator("blockquote")).toHaveText([/Hay un taller de huertos\./]);
  await page.getByRole("button", { name: "Escuchar en quechua" }).click();
  await page.getByText("Opciones de audio", { exact: true }).click();
  const enlace = page.getByRole("link", { name: "Descargar audio" });
  await expect(enlace).toBeVisible();
  const descarga = page.waitForEvent("download");
  await enlace.click();
  expect((await descarga).suggestedFilename()).toBe("simiaccess-seccion-1.wav");
  await page.screenshot({ path: datos.outputPath("resultado-simulado.png"), fullPage: true });
});

const bloquesRevision = [
  { id: "documento-1", etiqueta: "Requisitos", texto: "La inscripción al taller es gratuita y se realiza en la biblioteca." },
  { id: "documento-2", etiqueta: "Datos de contacto", texto: "Contacto ficticio: persona@example.test. Corregir o quitar antes de enviar." },
  { id: "documento-3", etiqueta: "Párrafo 3", texto: "Un párrafo que la persona puede vaciar durante la revisión." },
];
type EnvioExplicacion = { consentimiento: boolean; bloques: { id: string; texto: string }[] };

async function simularRevision(page: Page) {
  const envios: EnvioExplicacion[] = [];
  await page.route(origen + "/**", async (ruta) => {
    const solicitud = ruta.request();
    const path = new URL(solicitud.url()).pathname;
    if (solicitud.method() === "OPTIONS") return ruta.fulfill({ status: 204, headers: encabezados });
    if (path === "/health") return ruta.fulfill({ headers: encabezados, json: { proveedor: "Groq", llm_configurado: true } });
    if (path === "/api/extraer") return ruta.fulfill({ headers: encabezados, json: { bloques: bloquesRevision, avisos: [] } });
    if (path === "/api/explicar") {
      const envio = solicitud.postDataJSON() as EnvioExplicacion;
      envios.push(envio);
      return ruta.fulfill({ headers: encabezados, json: { secciones: [{
        tipo: "resumen", texto: "La inscripción es gratuita.",
        fuente: { bloque_id: envio.bloques[0].id, cita: envio.bloques[0].texto },
      }] } });
    }
    if (path === "/api/traducir") return ruta.fulfill({ headers: encabezados, json: { secciones: ["Qillqachakuyqa mana qullqillapaqmi."] } });
    return ruta.abort();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Probar con un documento de ejemplo" }).click();
  await expect(page.getByRole("textbox", { name: "Requisitos", exact: true })).toBeVisible();
  return envios;
}

test("quita bloques del envío, restaura el texto editado y bloquea un envío vacío", async ({ page }, datos) => {
  if (datos.project.name === "movil") await page.setViewportSize({ width: 390, height: 844 });
  const envios = await simularRevision(page);
  const generar = page.getByRole("button", { name: "Generar explicación" });
  const permiso = page.getByRole("checkbox", { name: /Groq/ });
  const contador = page.locator(".envio-contador");
  const contacto = page.getByRole("textbox", { name: "Datos de contacto", exact: true });
  const textoEditado = "Contacto ficticio corregido: nuevo@example.test.";

  await expect(contador).toHaveText("Se enviarán 3 de 3 bloques");
  await page.getByRole("textbox", { name: "Párrafo 3", exact: true }).fill(" \n\t ");
  await contacto.fill(textoEditado);
  await expect(contador).toHaveText("Se enviarán 2 de 3 bloques");
  await permiso.check();
  const quitar = page.getByRole("button", { name: "Quitar bloque 2: Datos de contacto", exact: true });
  await quitar.focus();
  await page.keyboard.press("Enter");
  await expect(permiso).not.toBeChecked();
  await expect(generar).toBeDisabled();
  await expect(contacto).toHaveCount(0);
  await expect(page.locator(".bloque-quitado .bloque-estado")).toContainText("No se enviará");
  await expect(contador).toHaveText("Se enviarán 1 de 3 bloques");
  await expect(page.locator(".contador")).toHaveText(`${bloquesRevision[0].texto.length} / 20 000 caracteres`);
  await page.screenshot({ path: datos.outputPath("bloque-quitado.png"), fullPage: true });

  await permiso.check();
  await generar.click();
  await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
  expect(envios).toEqual([{
    consentimiento: true,
    bloques: [{ id: "documento-1", texto: bloquesRevision[0].texto }],
  }]);
  expect(JSON.stringify(envios[0])).not.toContain(textoEditado);
  expect(JSON.stringify(envios[0])).not.toContain("documento-2");
  expect(JSON.stringify(envios[0])).not.toContain("documento-3");

  const restaurar = page.getByRole("button", { name: "Restaurar 2: Datos de contacto", exact: true });
  await restaurar.focus();
  await page.keyboard.press("Enter");
  await expect(contacto).toHaveValue(textoEditado);
  await expect(permiso).not.toBeChecked();
  await expect(page.locator(".lectura")).toHaveCount(0);
  await expect(contador).toHaveText("Se enviarán 2 de 3 bloques");
  await permiso.check();
  await generar.click();
  await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
  expect(envios).toHaveLength(2);
  expect(envios[1]).toEqual({ consentimiento: true, bloques: [
    { id: "documento-1", texto: bloquesRevision[0].texto },
    { id: "documento-2", texto: textoEditado },
  ] });

  // Quitar también borra una explicación ya terminada y revoca el permiso.
  await page.getByRole("button", { name: "Quitar bloque 1: Requisitos", exact: true }).click();
  await expect(permiso).not.toBeChecked();
  await expect(page.locator(".lectura")).toHaveCount(0);
  await page.getByRole("button", { name: "Restaurar 1: Requisitos", exact: true }).click();
  await permiso.check();
  await generar.click();
  await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
  expect(envios).toHaveLength(3);
  await page.getByRole("textbox", { name: "Requisitos", exact: true }).fill("Texto corregido.");
  await expect(permiso).not.toBeChecked();
  await expect(page.locator(".lectura")).toHaveCount(0);
  await permiso.check();
  await page.getByRole("button", { name: "Quitar bloque 1: Requisitos", exact: true }).click();
  await expect(permiso).not.toBeChecked();
  await quitar.click();
  await expect(contador).toHaveText("Se enviarán 0 de 3 bloques");
  await expect(page.getByText(/No hay bloques con texto para enviar/)).toBeVisible();
  await permiso.check();
  await expect(generar).toBeDisabled();
  // Incluso al restaurar un bloque vacío no se puede enviar nada.
  await page.getByRole("button", { name: "Quitar bloque 3: Párrafo 3", exact: true }).click();
  await page.getByRole("button", { name: "Restaurar 3: Párrafo 3", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Párrafo 3", exact: true })).toHaveValue(" \n\t ");
  await expect(contador).toHaveText("Se enviarán 0 de 3 bloques");
  await expect(generar).toBeDisabled();
  expect(envios).toHaveLength(3);
});

test("revisión operable con teclado y objetivos táctiles a 760 y 390 px", async ({ page }, datos) => {
  await simularRevision(page);
  for (const ancho of [760, 390]) {
    await page.setViewportSize({ width: ancho, height: 844 });
    const quitar = page.getByRole("button", { name: "Quitar bloque 2: Datos de contacto", exact: true });
    await quitar.focus();
    await expect(quitar).toBeFocused();
    // Tab recorre del botón a su caja de texto; Shift+Tab permite volver.
    await page.keyboard.press("Tab");
    await expect(page.getByRole("textbox", { name: "Datos de contacto", exact: true })).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Space");
    const restaurar = page.getByRole("button", { name: "Restaurar 2: Datos de contacto", exact: true });
    await expect(restaurar).toBeFocused();
    for (const control of [restaurar, page.locator(".consentimiento"), page.getByRole("button", { name: "Generar explicación" })]) {
      const dimensiones = await control.boundingBox();
      expect(dimensiones).not.toBeNull();
      expect(dimensiones!.height).toBeGreaterThanOrEqual(44);
      expect(dimensiones!.width).toBeGreaterThanOrEqual(44);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: datos.outputPath(`revision-${ancho}.png`), fullPage: true });
    await page.keyboard.press("Enter");
    await expect(page.getByRole("textbox", { name: "Datos de contacto", exact: true })).toHaveValue(bloquesRevision[1].texto);
  }
});

test("anuncia las etapas y explica el bloqueo de reproducción sin ocultar controles", async ({ page }, datos) => {
  await page.addInitScript(() => {
    HTMLMediaElement.prototype.play = () => Promise.reject(new DOMException("Bloqueado por prueba", "NotAllowedError"));
    const revocar = URL.revokeObjectURL.bind(URL);
    (window as Window & { urlsRevocadas?: string[] }).urlsRevocadas = [];
    URL.revokeObjectURL = (url) => {
      (window as Window & { urlsRevocadas?: string[] }).urlsRevocadas!.push(url);
      revocar(url);
    };
  });
  const etapas: string[] = [];
  await page.route(origen + "/**", async (ruta) => {
    const path = new URL(ruta.request().url()).pathname;
    if (ruta.request().method() === "OPTIONS") return ruta.fulfill({ status: 204, headers: encabezados });
    if (path === "/health") return ruta.fulfill({ headers: encabezados, json: { proveedor: "Groq" } });
    if (path === "/api/extraer") return ruta.fulfill({ headers: encabezados, json: { bloques: [bloquesRevision[0]], avisos: [] } });
    const mensajes: Record<string, string> = {
      "/api/explicar": "Preparando la explicación", "/api/traducir": "Traduciendo", "/api/audio": "Preparando el audio",
    };
    if (mensajes[path]) {
      const progreso = page.locator('main > [aria-live="polite"]');
      await expect(progreso).toBeVisible();
      await expect(progreso).toHaveText(`${mensajes[path]}. Puede tardar un poco.`);
      etapas.push(mensajes[path]);
      await page.screenshot({ path: datos.outputPath(`espera-${path.split("/").pop()}.png`), fullPage: true });
    }
    if (path === "/api/explicar") return ruta.fulfill({ headers: encabezados, json: { secciones: [{
      tipo: "resumen", texto: espanol[0], fuente: { bloque_id: "documento-1", cita: bloquesRevision[0].texto },
    }] } });
    if (path === "/api/traducir") return ruta.fulfill({ headers: encabezados, json: { secciones: [quechua[0]] } });
    if (path === "/api/audio") return ruta.fulfill({ headers: encabezados, contentType: "audio/wav", body: wavDePrueba() });
    return ruta.abort();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Probar con un documento de ejemplo" }).click();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Generar explicación" }).click();
  await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
  await page.getByRole("button", { name: "Escuchar en quechua" }).click();
  const aviso = page.getByText("Toca ▶ para escuchar", { exact: true });
  await expect(aviso).toBeVisible();
  // El elemento audio conserva controles nativos y su URL Blob.
  const reproductor = page.locator("audio");
  await expect(reproductor).toHaveCount(1);
  await expect(reproductor).toBeVisible();
  await expect(reproductor).toHaveAttribute("controls", "");
  const url = await reproductor.getAttribute("src");
  expect(url).toMatch(/^blob:/);
  await reproductor.dispatchEvent("pause");
  await expect(aviso).toBeVisible();
  await page.screenshot({ path: datos.outputPath("audio-bloqueado.png"), fullPage: true });
  await reproductor.dispatchEvent("playing");
  await expect(aviso).toHaveCount(0);
  await expect(reproductor).toHaveAttribute("controls", "");
  expect(etapas).toEqual(["Preparando la explicación", "Traduciendo", "Preparando el audio"]);
  await page.getByRole("textbox", { name: "Requisitos", exact: true }).fill("Texto corregido.");
  await expect.poll(() => page.evaluate(() => (window as Window & { urlsRevocadas?: string[] }).urlsRevocadas)).toContain(url);
});

const seccionesDePrueba = [{ tipo: "resumen", texto: espanol[0],
  fuente: { bloque_id: "documento-1", cita: bloquesRevision[0].texto } }];

for (const caso of [
  // Una categoría sola conserva el mensaje, pero no autoriza reintentos.
  { nombre: "ocupado", estado: 429, categoria: "ocupado", mensaje: "La demo sigue atendiendo otra solicitud. Puedes reintentar en unos segundos." },
  { nombre: "solicitudes", estado: 429, categoria: "limite_solicitudes", mensaje: "Hiciste muchas solicitudes seguidas. Espera un minuto e inténtalo otra vez." },
  { nombre: "ia", estado: 429, categoria: "limite_ia", mensaje: "Se alcanzó el límite de explicaciones por ahora. Inténtalo más tarde." },
  { nombre: "502", estado: 502, categoria: "servicio_externo", mensaje: "El servicio no respondió bien. Tu texto sigue aquí; puedes reintentar." },
  { nombre: "504", estado: 504, categoria: "tiempo_agotado", mensaje: "La operación tardó demasiado. Tu texto sigue aquí; puedes reintentar." },
  { nombre: "red", estado: 0, categoria: "", mensaje: "No se pudo contactar a SimiAccess. Comprueba tu conexión e intenta de nuevo." },
  { nombre: "antiguo", estado: 502, categoria: "", mensaje: "Mensaje del servidor anterior." },
]) {
  test(`error ${caso.nombre} conserva revisión y permite reintentar manualmente`, async ({ page }) => {
    await simularRevision(page);
    let llamadas = 0;
    await page.route(origen + "/api/explicar", (ruta) => {
      if (ruta.request().method() === "OPTIONS") return ruta.fulfill({ status: 204, headers: encabezados });
      llamadas++;
      if (llamadas > 1) return ruta.fulfill({ headers: encabezados, json: { secciones: seccionesDePrueba } });
      if (caso.nombre === "red") return ruta.abort("failed");
      return ruta.fulfill({ status: caso.estado, headers: encabezados, json: {
        error: "Mensaje del servidor anterior.",
        ...(caso.categoria ? { codigo: "codigo_anterior", categoria: caso.categoria } : {}),
      } });
    });
    const texto = page.getByRole("textbox", { name: "Requisitos", exact: true });
    await texto.fill("Revisión que debe conservarse.");
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Generar explicación" }).click();
    await expect(page.getByRole("alert")).toHaveText(caso.mensaje);
    await expect(texto).toHaveValue("Revisión que debe conservarse.");
    await expect(page.getByRole("checkbox")).toBeChecked();
    expect(llamadas).toBe(1);
    await page.getByRole("button", { name: "Reintentar explicación" }).click();
    await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
    expect(llamadas).toBe(2);
  });
}

test("conserva explicación tras fallo de traducción y traducción tras fallo de audio", async ({ page }) => {
  await simularRevision(page);
  let traducciones = 0;
  let audios = 0;
  await page.route(origen + "/api/traducir", (ruta) => {
    if (ruta.request().method() === "OPTIONS") return ruta.fulfill({ status: 204, headers: encabezados });
    traducciones++;
    if (traducciones === 1) return ruta.fulfill({ status: 504, headers: encabezados,
      json: { error: "Plazo", codigo: "tiempo_inferencia", categoria: "tiempo_agotado" } });
    return ruta.fulfill({ headers: encabezados, json: { secciones: [quechua[0]] } });
  });
  await page.route(origen + "/api/audio", (ruta) => {
    if (ruta.request().method() === "OPTIONS") return ruta.fulfill({ status: 204, headers: encabezados });
    audios++;
    if (audios === 1) return ruta.fulfill({ status: 502, headers: encabezados,
      json: { error: "Inferencia", codigo: "inferencia_incompleta", categoria: "modelo" } });
    return ruta.fulfill({ headers: encabezados, contentType: "audio/wav", body: wavDePrueba() });
  });
  const texto = page.getByRole("textbox", { name: "Requisitos", exact: true });
  await texto.fill("Texto revisado que permanece.");
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Generar explicación" }).click();
  await expect(page.getByRole("alert")).toContainText("La operación tardó demasiado.");
  await expect(page.locator(".lectura[lang=es] > p")).toHaveText("La inscripción es gratuita.");
  await expect(texto).toHaveValue("Texto revisado que permanece.");
  await expect(page.getByRole("checkbox")).toBeChecked();
  expect(traducciones).toBe(1);
  await page.getByRole("button", { name: "Reintentar traducción" }).click();
  await expect(page.locator(".lectura[lang=quy] > p")).toHaveText([quechua[0]]);
  await page.getByRole("button", { name: "Escuchar en quechua" }).click();
  await expect(page.getByRole("alert")).toContainText("El modelo no terminó el resultado.");
  await expect(page.locator(".lectura[lang=quy] > p")).toHaveText([quechua[0]]);
  await page.locator("details.fuentes summary").click();
  await expect(page.locator(".referencias > p").first()).toHaveText("La inscripción es gratuita.");
  await expect(texto).toHaveValue("Texto revisado que permanece.");
  await expect(page.getByRole("checkbox")).toBeChecked();
  expect(audios).toBe(1);
  await page.getByRole("button", { name: "Reintentar audio" }).click();
  await expect(page.locator("audio")).toBeVisible();
  expect(audios).toBe(2);
  expect(traducciones).toBe(2);
});
