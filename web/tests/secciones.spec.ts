import { expect, test } from "@playwright/test";
import type { Page, Route } from "@playwright/test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const origen = "http://127.0.0.1:8765";
const headers = { "access-control-allow-origin": "*", "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "content-type" };
const fuente = readFileSync(new URL("../public/convocatoria-ejemplo.txt", import.meta.url), "utf8");
const textos = ["Hay un taller ficticio de huertos.", "Lleva tu DNI para inscribirte.", "Hay 25 cupos."];
const secciones = textos.map((texto, i) => ({ tipo: i === 0 ? "resumen" : "dato", texto,
  fuente: { bloque_id: "documento", cita: fuente.slice(0, 320) } }));
const salidas = textos.map((_, i) => `Salida simulada de la sección ${i + 1}.`);
function wav() {
  const b = Buffer.alloc(44 + 32000);
  b.write("RIFF"); b.writeUInt32LE(b.length - 8, 4); b.write("WAVEfmt ", 8);
  b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(16000, 24); b.writeUInt32LE(32000, 28); b.writeUInt16LE(2, 32);
  b.writeUInt16LE(16, 34); b.write("data", 36); b.writeUInt32LE(b.length - 44, 40);
  return b;
}
type Registro = { ruta: string; i: number };
const liberaciones = new Set<() => void>();
function barrera() {
  let resolver!: () => void;
  const espera = new Promise<void>(resolve => { resolver = resolve; });
  const liberar = () => { resolver(); liberaciones.delete(liberar); };
  liberaciones.add(liberar);
  return { espera, liberar };
}
test.afterEach(() => { for (const liberar of liberaciones) liberar(); });

async function simular(page: Page, fallo?: (ruta: Route, i: number, path: string) => Promise<boolean>) {
  await page.addInitScript(() => {
    // No reproducir audio real: el test dispara ended de manera explícita.
    HTMLMediaElement.prototype.play = function () { this.dispatchEvent(new Event("playing")); return Promise.resolve(); };
    HTMLMediaElement.prototype.pause = () => {};
    const original = URL.revokeObjectURL.bind(URL);
    (window as Window & { revocadas?: string[] }).revocadas = [];
    URL.revokeObjectURL = url => {
      (window as Window & { revocadas?: string[] }).revocadas!.push(url); original(url);
    };
  });
  const registro: Registro[] = [];
  const terminadas: Registro[] = [];
  let activas = 0;
  let maxActivas = 0;
  await page.route(origen + "/**", async r => {
    if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers });
    const path = new URL(r.request().url()).pathname;
    if (path === "/health") return r.fulfill({ headers, json: { proveedor: "Simulado" } });
    if (path === "/api/extraer") return r.fulfill({ headers, json: {
      bloques: [{ id: "documento", etiqueta: "Documento ficticio", texto: fuente }], avisos: [],
    } });
    if (path === "/api/explicar") return r.fulfill({ headers, json: { secciones, avisos: [[], [], []] } });
    const datos = r.request().postDataJSON();
    expect(datos.secciones).toHaveLength(1);
    const i = (path.endsWith("traducir") ? textos : salidas).indexOf(datos.secciones[0]);
    expect(i).toBeGreaterThanOrEqual(0);
    registro.push({ ruta: path, i });
    maxActivas = Math.max(maxActivas, ++activas);
    try {
      if (await fallo?.(r, i, path)) return;
      if (path.endsWith("traducir")) await r.fulfill({ headers, json: { secciones: [salidas[i]], avisos: [[{
        nivel: "info", tipo: "prueba", detalle: `Comprueba los datos de la sección ${i + 1}.`,
      }]] } });
      else await r.fulfill({ headers, contentType: "audio/wav", body: wav() });
    } finally { activas--; terminadas.push({ ruta: path, i }); }
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Probar con un documento de ejemplo" }).click();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Generar explicación" }).click();
  return { registro, terminadas, maxActivas: () => maxActivas };
}

async function opciones(page: Page) {
  if (!await page.locator('.opciones-audio').getAttribute('open').then(v => v !== null))
    await page.getByText('Opciones de audio', { exact: true }).click();
}
async function elegir(page: Page, i: number) {
  await opciones(page);
  await page.getByLabel('Ir a una parte').selectOption(String(i));
  await expect(page.locator('.avance-lectura')).toHaveText(`Parte ${i + 1} de 3`);
}
async function terminado(ejecucion: Awaited<ReturnType<typeof simular>>, i: number, ruta = '/api/audio') {
  await expect.poll(() => ejecucion.terminadas.some(r => r.i === i && r.ruta === ruta)).toBe(true);
}

test('la vista principal tiene un solo reproductor y precarga sin exponer la cola', async ({ page }, datos) => {
  const ejecucion = await simular(page);
  await expect(page.locator('.lectura[lang=quy] > p')).toHaveText(salidas[0]);
  await expect(page.locator('.opciones-audio')).not.toHaveAttribute('open');
  await expect(page.getByRole('list', { name: 'Estado de las secciones' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Siguiente', exact: true })).toHaveCount(0);
  expect(ejecucion.registro).toEqual([{ ruta: '/api/traducir', i: 0 }]);
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  const audio = page.locator('audio');
  await expect(audio).toBeVisible();
  await expect(page.getByRole('button', { name: 'Escuchar en quechua' })).toHaveCount(0);
  await terminado(ejecucion, 1);
  expect(ejecucion.registro).toHaveLength(4);
  expect(ejecucion.registro.some(r => r.i === 2)).toBe(false);
  const primeraUrl = await audio.getAttribute('src');
  await opciones(page);
  await page.getByText('Más despacio', { exact: true }).click();
  await expect.poll(() => audio.evaluate((el: HTMLAudioElement) => el.playbackRate)).toBe(.85);
  await audio.dispatchEvent('ended');
  await expect(page.locator('.lectura > p')).toHaveText(salidas[1]);
  await terminado(ejecucion, 2);
  await expect.poll(() => audio.evaluate((el: HTMLAudioElement) => el.playbackRate)).toBe(.85);
  const enlace = page.getByRole('link', { name: 'Descargar audio' });
  await expect(enlace).toHaveAttribute('download', 'simiaccess-seccion-2.wav');
  const descarga = page.waitForEvent('download');
  await enlace.click();
  expect((await descarga).suggestedFilename()).toBe('simiaccess-seccion-2.wav');
  await expect.poll(() => page.evaluate(() => (window as Window & { revocadas?: string[] }).revocadas)).toContain(primeraUrl);
  const antes = ejecucion.registro.length;
  await elegir(page, 0);
  await expect(page.locator('.lectura > p')).toHaveText(salidas[0]);
  await expect(page.locator('audio')).toBeVisible();
  expect(ejecucion.registro).toHaveLength(antes);
  await elegir(page, 2);
  await expect(page.locator('.lectura > p')).toHaveText(salidas[2]);
  await audio.dispatchEvent('ended');
  await expect(page.locator('.avance-lectura')).toHaveText('Parte 3 de 3');
  expect(ejecucion.maxActivas()).toBe(1);
  await page.getByText('Opciones de audio', { exact: true }).click();
  for (const width of [360, 390, 768]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  const width = datos.project.name === 'movil' ? 390 : 1280;
  await page.setViewportSize({ width, height: width === 390 ? 844 : 800 });
  await page.locator('.resultado').scrollIntoViewIfNeeded();
  await page.screenshot({ path: fileURLToPath(new URL(`../../docs/capturas/secciones-${width}.png`, import.meta.url)), scale: 'css' });
});

test('reintenta solo la etapa fallida y conserva la traducción', async ({ page }) => {
  let traducciones = 0, audios = 0;
  const ejecucion = await simular(page, async (ruta, i, path) => {
    if (i !== 1) return false;
    if ((path.endsWith('traducir') && ++traducciones === 1) || (path.endsWith('audio') && ++audios === 1)) {
      await ruta.fulfill({ status: 502, headers, json: { codigo: 'inferencia_incompleta' } }); return true;
    }
    return false;
  });
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  await expect(page.locator('audio')).toBeVisible();
  await page.locator('audio').dispatchEvent('ended');
  await page.getByRole('button', { name: 'Reintentar traducción' }).click();
  await page.getByRole('button', { name: 'Reintentar audio' }).click();
  await expect(page.locator('.lectura > p')).toHaveText(salidas[1]);
  await expect(page.locator('audio')).toBeVisible();
  expect(ejecucion.registro.filter(r => r.i === 0)).toHaveLength(2);
  expect(ejecucion.registro.filter(r => r.i === 1 && r.ruta.endsWith('traducir'))).toHaveLength(2);
  expect(ejecucion.registro.filter(r => r.i === 1 && r.ruta.endsWith('audio'))).toHaveLength(2);
});

test('elegir otra parte durante una solicitud no solapa inferencias y libera las URL', async ({ page }) => {
  const { espera, liberar } = barrera();
  const ejecucion = await simular(page, async (_ruta, i, path) => {
    if (i === 0 && path.endsWith('audio')) await espera;
    return false;
  });
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  await expect.poll(() => ejecucion.registro.length).toBe(2);
  await elegir(page, 1);
  await expect(page.locator('.por-secciones .progreso')).toHaveText('Preparando esta parte…');
  expect(ejecucion.registro).toHaveLength(2);
  liberar();
  await expect(page.locator('.lectura > p')).toHaveText(salidas[1]);
  expect(ejecucion.maxActivas()).toBe(1);
  await elegir(page, 0);
  await expect(page.locator('audio')).toBeVisible();
  const url = await page.locator('audio').getAttribute('src');
  await page.getByRole('textbox').fill('Texto ficticio corregido.');
  await expect(page.locator('audio')).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => (window as Window & { revocadas?: string[] }).revocadas)).toContain(url);
});

test('cancelar una espera conserva el audio anterior y permite reintentar', async ({ page }) => {
  let ocupado = true;
  const ejecucion = await simular(page, async (ruta, i, path) => {
    if (i === 1 && ocupado && path.endsWith('traducir')) {
      await ruta.fulfill({ status: 429, headers: { ...headers, 'Retry-After': '5' }, json: { codigo: 'ocupado' } }); return true;
    }
    return false;
  });
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  await expect(page.locator('audio')).toBeVisible();
  await page.clock.install();
  await page.locator('audio').dispatchEvent('ended');
  await page.getByRole('button', { name: 'Cancelar espera' }).click();
  await page.clock.runFor(6000);
  await expect(page.getByRole('alert')).toContainText('Se canceló la espera');
  expect(ejecucion.registro.filter(r => r.i === 1)).toHaveLength(1);
  ocupado = false;
  await page.getByRole('button', { name: 'Reintentar traducción' }).click();
  await expect(page.locator('audio')).toBeVisible();
  expect(ejecucion.registro.filter(r => r.i === 0)).toHaveLength(2);
});

test('la selección tiene prioridad frente al audio de una precarga', async ({ page }) => {
  const { espera, liberar } = barrera();
  const ejecucion = await simular(page, async (_ruta, i, path) => {
    if (i === 1 && path.endsWith('traducir')) await espera;
    return false;
  });
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  await expect.poll(() => ejecucion.registro.length).toBe(3);
  await elegir(page, 2);
  expect(ejecucion.registro).toHaveLength(3);
  liberar();
  await expect(page.locator('.lectura > p')).toHaveText(salidas[2]);
  await expect(page.locator('audio')).toBeVisible();
  expect(ejecucion.registro).toEqual([
    { ruta: '/api/traducir', i: 0 }, { ruta: '/api/audio', i: 0 }, { ruta: '/api/traducir', i: 1 },
    { ruta: '/api/traducir', i: 2 }, { ruta: '/api/audio', i: 2 },
  ]);
  expect(ejecucion.maxActivas()).toBe(1);
});

test('pausar detiene nuevas etapas y cambiar velocidad no reanuda', async ({ page }) => {
  const { espera, liberar } = barrera();
  const ejecucion = await simular(page, async (_ruta, i, path) => {
    if (i === 1 && path.endsWith('traducir')) await espera;
    return false;
  });
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  await expect.poll(() => ejecucion.registro.length).toBe(3);
  await page.locator('audio').dispatchEvent('pause');
  liberar();
  await terminado(ejecucion, 1, '/api/traducir');
  await opciones(page);
  await page.getByText('Más despacio', { exact: true }).click();
  expect(ejecucion.registro).toHaveLength(3);
  await page.locator('audio').dispatchEvent('playing');
  await terminado(ejecucion, 1);
  expect(ejecucion.registro.filter(r => r.i === 1)).toEqual([{ ruta: '/api/traducir', i: 1 }, { ruta: '/api/audio', i: 1 }]);
  expect(ejecucion.registro.some(r => r.i === 2)).toBe(false);
});

test('el fallo de precarga se muestra al llegar a esa parte sin interrumpir la actual', async ({ page }) => {
  let fallar = true;
  const ejecucion = await simular(page, async (ruta, i, path) => {
    if (i === 1 && path.endsWith('audio') && fallar) {
      await ruta.fulfill({ status: 502, headers, json: { codigo: 'inferencia_incompleta' } }); return true;
    }
    return false;
  });
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  await terminado(ejecucion, 1);
  await expect(page.locator('.lectura > p')).toHaveText(salidas[0]);
  await expect(page.locator('audio')).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
  await page.locator('audio').dispatchEvent('ended');
  await expect(page.getByRole('button', { name: 'Reintentar audio' })).toBeVisible();
  fallar = false;
  await page.getByRole('button', { name: 'Reintentar audio' }).click();
  await expect(page.locator('audio')).toBeVisible();
  expect(ejecucion.registro.filter(r => r.i === 1 && r.ruta.endsWith('traducir'))).toHaveLength(1);
  expect(ejecucion.maxActivas()).toBe(1);
});

test('el bloqueo de reproducción espera a que el usuario reproduzca antes de anticipar', async ({ page }) => {
  const ejecucion = await simular(page);
  await page.evaluate(() => { HTMLMediaElement.prototype.play = () => Promise.reject(new DOMException('Bloqueo simulado', 'NotAllowedError')); });
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  await expect(page.getByText('Toca ▶ para escuchar', { exact: true })).toBeVisible();
  expect(ejecucion.registro).toHaveLength(2);
  await page.locator('audio').dispatchEvent('playing');
  await terminado(ejecucion, 1);
  expect(ejecucion.registro).toHaveLength(4);
});

test('español, fuentes y avisos informativos se consultan bajo demanda', async ({ page }) => {
  await simular(page);
  const cita = 'Inscripciones hasta el 15/10/2026 a las 17:00, sin prórroga.';
  const conFuentes = secciones.map((s, i) => ({ ...s, fuente: { bloque_id: 'documento', cita: `Cita ficticia de la sección ${i + 1}.` } }));
  await page.route(origen + '/api/explicar', r => r.fulfill({ headers, json: {
    secciones: conFuentes, avisos: [[{ nivel: 'warning', tipo: 'prueba', detalle: 'Revisa la hora límite.' }], [], []],
    revision: [{ fuente: { bloque_id: 'documento', cita }, motivos: ['Comprueba 17:00 y el plazo sin ampliación.'] }],
  } }));
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await page.getByRole('button', { name: 'Generar explicación' }).click();
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await expect(page.locator('.lectura .dato-warning')).toContainText('hora límite');
  await expect(page.locator('.lectura .dato-info')).toHaveCount(0);
  await page.getByText('Ver español y original', { exact: true }).click();
  await expect(page.locator('.fuentes .referencias > p').first()).toHaveText(textos[0]);
  await expect(page.locator('.fuentes blockquote')).toContainText('sección 1');
  await elegir(page, 1);
  await expect(page.locator('.lectura > p')).toHaveText(salidas[1]);
  await expect(page.locator('.fuentes')).not.toHaveAttribute('open');
  await page.getByText('Ver español y original', { exact: true }).click();
  await expect(page.locator('.fuentes .referencias > p').first()).toHaveText(textos[1]);
  await expect(page.locator('.fuentes blockquote')).toContainText('sección 2');
  await page.getByText('Hay datos por comprobar', { exact: true }).click();
  await expect(page.locator('.revision-datos blockquote')).toContainText(cita);
  await expect(page.locator('.revision-datos cite')).toHaveText('Documento ficticio');
});

test('regenera solo el audio liberado al volver a una parte antigua', async ({ page }) => {
  const ejecucion = await simular(page);
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  await terminado(ejecucion, 1);
  await page.locator('audio').dispatchEvent('ended');
  await expect(page.locator('.lectura > p')).toHaveText(salidas[1]);
  await terminado(ejecucion, 2);
  await page.locator('audio').dispatchEvent('ended');
  await expect(page.locator('.lectura > p')).toHaveText(salidas[2]);
  await elegir(page, 0);
  await expect(page.locator('audio')).toBeVisible();
  expect(ejecucion.registro.filter(r => r.i === 0 && r.ruta.endsWith('traducir'))).toHaveLength(1);
  expect(ejecucion.registro.filter(r => r.i === 0 && r.ruta.endsWith('audio'))).toHaveLength(2);
});

test('opciones identifican la parte, ofrecen velocidades visibles y explican la descarga', async ({ page }, datos) => {
  const ejecucion = await simular(page);
  await expect(page.locator('.lectura[lang=quy]')).toBeVisible();
  await opciones(page);
  const panel = page.locator('.opciones-audio');
  await expect(page.getByLabel('Ir a una parte')).toHaveValue('0');
  await expect(page.getByLabel('Ir a una parte').locator('option').nth(1)).toContainText('Lleva tu DNI');
  await expect(page.getByRole('button', { name: 'Anterior', exact: true })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Siguiente', exact: true })).toBeEnabled();
  await expect(page.getByRole('button', { name: 'Descargar audio' })).toBeDisabled();
  await expect(panel).toContainText('Escucha esta parte para preparar la descarga.');
  await expect(page.getByRole('radio', { name: 'Normal', exact: true })).toBeChecked();
  // Flechas nativas del grupo de radios: también operable sin ratón.
  await page.getByRole('radio', { name: 'Normal', exact: true }).focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByRole('radio', { name: 'Más despacio', exact: true })).toBeChecked();
  expect(ejecucion.registro).toHaveLength(1);
  await page.getByRole('button', { name: 'Escuchar en quechua' }).click();
  await expect(page.locator('audio')).toBeVisible();
  await expect.poll(() => page.locator('audio').evaluate((el: HTMLAudioElement) => el.playbackRate)).toBe(.85);
  await expect(page.getByRole('link', { name: 'Descargar audio' })).toHaveAttribute('download', 'simiaccess-seccion-1.wav');
  await expect(panel).toContainText('Solo la parte 1 · Formato WAV');
  await terminado(ejecucion, 1);
  await page.getByRole('button', { name: 'Siguiente', exact: true }).click();
  await expect(page.locator('.lectura > p')).toHaveText(salidas[1]);
  await expect(panel).toContainText('Solo la parte 2 · Formato WAV');
  await expect(page.getByRole('link', { name: 'Descargar audio' })).toHaveAttribute('download', 'simiaccess-seccion-2.wav');
  const width = datos.project.name === 'movil' ? 390 : 1280;
  for (const ancho of [320, 390, 768, width]) {
    await page.setViewportSize({ width: ancho, height: 844 });
    const desbordes = await panel.evaluate(panel => [...panel.querySelectorAll('*')]
      .filter(el => getComputedStyle(el).position !== 'absolute' && el.getBoundingClientRect().right > panel.getBoundingClientRect().right + 1)
      .map(el => ({ elemento: el.tagName, clase: el.className, ancho: el.getBoundingClientRect().width })));
    expect(desbordes).toEqual([]);
    for (const control of await panel.locator('.navegacion-secciones button, select, .ritmos-audio label').all()) {
      const caja = await control.boundingBox();
      expect(Math.round(caja!.height)).toBeGreaterThanOrEqual(44);
      expect(Math.round(caja!.width)).toBeGreaterThanOrEqual(44);
    }
  }
  await panel.screenshot({ path: fileURLToPath(new URL(`../../docs/capturas/opciones-audio-${width}.png`, import.meta.url)), scale: 'css' });
});


