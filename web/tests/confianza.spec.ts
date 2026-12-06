import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const origen = "http://127.0.0.1:8765";
export const headers = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, OPTIONS",
  "access-control-allow-headers": "content-type",
  "access-control-expose-headers": "Retry-After",
};
const fuente = readFileSync(new URL("../public/convocatoria-ejemplo.txt", import.meta.url), "utf8");
export const secciones = [{ tipo: "resumen", texto: "Solo pueden participar mayores de 18 años. Lleva tu DNI.",
  fuente: { bloque_id: "documento", cita: fuente.slice(0, 320) } }];

export async function simular(page: Page) {
  await page.route(origen + "/**", r => {
    const path = new URL(r.request().url()).pathname;
    if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers });
    if (path === "/health") return r.fulfill({ headers, json: { proveedor: "Proveedor simulado" } });
    if (path === "/api/extraer") return r.fulfill({ headers, json: {
      bloques: [{ id: "documento", etiqueta: "Documento ficticio", texto: fuente }], avisos: [],
    } });
    if (path === "/api/explicar") return r.fulfill({ headers, json: { secciones, avisos: [[]] } });
    if (path === "/api/traducir") return r.fulfill({ headers, json: {
      secciones: ["Salida simulada para probar la interfaz. No es una traducción validada."], avisos: [[]],
    } });
    return r.abort();
  });
}

test("atribuciones y capturas del documento ficticio", async ({ page }, datos) => {
  const width = datos.project.name === "movil" ? 390 : 1280;
  const height = width === 390 ? 844 : 800;
  await page.setViewportSize({ width, height });
  await simular(page);
  const avisos = [[
    { nivel: "warning", tipo: "restriccion_nueva", detalle: "La explicación podría añadir una condición de exclusividad. Revisa los requisitos del taller ficticio." },
    { nivel: "info", tipo: "cifra_perdida", detalle: "Comprueba las fechas del taller ficticio." },
  ]];
  await page.route(origen + "/api/explicar", r => r.fulfill({ headers, json: { secciones, avisos } }));
  await page.route(origen + "/api/traducir", r => r.fulfill({ headers, json: {
    secciones: ["Salida simulada del taller ficticio para comprobar los avisos. No es una traducción validada."], avisos,
  } }));
  await abrirRevision(page);
  await page.evaluate(() => scrollTo(0, 0));
  const captura = (nombre: string) => fileURLToPath(new URL(`../../docs/capturas/${nombre}-${width}x${height}.png`, import.meta.url));
  await page.getByRole("button", { name: "Generar explicación" }).click();
  await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
  await page.locator(".fuentes summary").click();
  await page.locator(".lectura").scrollIntoViewIfNeeded();
  await expect(page.locator(".lectura .dato-warning")).toBeVisible();
  // Contraste de las nuevas superficies (WCAG sRGB, texto normal >= 4.5).
  const contraste = await page.locator(".dato-warning").first().evaluate(el => {
    const s = getComputedStyle(el);
    const luminancia = (color: string) => {
      const rgb = color.match(/\d+/g)!.slice(0, 3).map(Number).map(v => v / 255)
        .map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
      return rgb[0] * .2126 + rgb[1] * .7152 + rgb[2] * .0722;
    };
    return (luminancia(s.backgroundColor) + .05) / (luminancia(s.color) + .05);
  });
  expect(contraste).toBeGreaterThanOrEqual(4.5);
  await page.screenshot({ path: captura("avisos"), scale: "css" });
  const pie = page.getByRole("contentinfo");
  await pie.scrollIntoViewIfNeeded();
  await expect(pie).toContainText("SimiAccess es un prototipo: no sustituye a un traductor profesional ni a asesoría especializada.");
  await expect(pie).toContainText("El texto revisado se envía a un proveedor externo de IA solo con tu permiso.");
  await expect(pie.getByRole("link", { name: "facebook/nllb-200-distilled-600M" })).toHaveAttribute("href", "https://huggingface.co/facebook/nllb-200-distilled-600M");
  await expect(pie.getByRole("link", { name: "facebook/mms-tts-quy" })).toHaveAttribute("href", "https://huggingface.co/facebook/mms-tts-quy/blob/main/README.md");
  await expect(pie.getByRole("link", { name: "CC BY-NC 4.0" })).toHaveAttribute("href", "https://creativecommons.org/licenses/by-nc/4.0/");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: captura("pie"), scale: "css" });
});

export async function abrirRevision(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Probar con un documento de ejemplo" }).click();
  await page.getByRole("checkbox").check();
}

for (const nivel of ["warning", "info", "sin avisos"] as const) {
  test(`avisos ${nivel} junto a explicación, traducción y fuentes`, async ({ page }) => {
    await simular(page);
    const avisos = nivel === "sin avisos" ? [[]] : [[{ nivel, tipo: "prueba",
      detalle: "Revisa los requisitos de participación del taller ficticio." }]];
    await page.route(origen + "/api/explicar", r => r.fulfill({ headers, json: { secciones, avisos } }));
    let llamadas = 0;
    await page.route(origen + "/api/traducir", r => {
      if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers });
      if (++llamadas === 1) return r.fulfill({ status: 504, headers,
        json: { codigo: "tiempo_inferencia", error: "Plazo simulado." } });
      return r.fulfill({ headers, json: { secciones: ["Salida simulada del taller ficticio."], avisos } });
    });
    await abrirRevision(page);
    await page.getByRole("button", { name: "Generar explicación" }).click();
    await expect(page.locator(".lectura[lang=es]")).toBeVisible();
    const selector = nivel === "warning" ? ".dato-warning" : ".dato-info";
    if (nivel !== "warning") await expect(page.locator(".lectura .dato-warning, .lectura .dato-info")).toHaveCount(0);
    else {
      await expect(page.locator(".lectura " + selector)).toBeVisible();
      await expect(page.locator(".lectura " + selector)).toContainText(nivel === "warning" ? "Revisa este dato" : "Confirma en el documento:");
      await expect(page.locator(".lectura .avisos-seccion")).toHaveAttribute("lang", "es");
    }
    await page.locator(".fuentes summary").click();
    if (nivel !== "sin avisos") await expect(page.locator(".referencias " + selector)).toBeVisible();
    await page.getByRole("button", { name: "Reintentar traducción" }).click();
    await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
    if (nivel === "warning") await expect(page.locator(".lectura " + selector)).toBeVisible();
    else if (nivel === "info") {
      await expect(page.locator(".lectura .dato-info")).toHaveCount(0);
      await expect(page.locator(".referencias .dato-info")).toBeVisible();
    }
    else await expect(page.locator(".dato-warning, .dato-info")).toHaveCount(0);
    await expect(page.getByText("Los avisos ayudan a revisar. Que no haya avisos no garantiza que todo esté bien.", { exact: true })).toBeVisible();
    for (const width of [360, 390, 768]) {
      await page.setViewportSize({ width, height: 844 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    }
  });
}

test("ocupado respeta Retry-After, anuncia la espera y luego continúa", async ({ page }) => {
  await simular(page);
  const tiempos: number[] = [];
  await page.route(origen + "/api/explicar", r => {
    if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers });
    tiempos.push(Date.now());
    if (tiempos.length === 1) return r.fulfill({ status: 429, headers: { ...headers, "Retry-After": "2" },
      json: { codigo: "ocupado", error: "Ocupado simulado." } });
    return r.fulfill({ headers, json: { secciones, avisos: [[]] } });
  });
  await abrirRevision(page);
  await page.getByRole("button", { name: "Generar explicación" }).click();
  await expect(page.locator(".estado-etapa")).toHaveText("La demo está atendiendo otra solicitud. Reintentando…");
  await expect(page.getByRole("button", { name: "Cancelar espera" })).toBeVisible();
  await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
  expect(tiempos).toHaveLength(2);
  expect(tiempos[1] - tiempos[0]).toBeGreaterThanOrEqual(1900);
  await expect(page.getByRole("button", { name: "Cancelar espera" })).toHaveCount(0);
});

test("ocupado agota tres intentos con espera creciente y permite reintento manual", async ({ page }) => {
  await simular(page);
  const tiempos: number[] = [];
  await page.route(origen + "/api/explicar", r => {
    if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers });
    tiempos.push(Date.now());
    return r.fulfill({ status: 429, headers, json: { codigo: "ocupado", error: "Ocupado simulado." } });
  });
  await abrirRevision(page);
  const texto = await page.getByRole("textbox").inputValue();
  await page.getByRole("button", { name: "Generar explicación" }).click();
  await expect(page.getByRole("alert")).toContainText("La demo sigue atendiendo otra solicitud.");
  expect(tiempos).toHaveLength(3);
  expect(tiempos[1] - tiempos[0]).toBeGreaterThanOrEqual(900);
  expect(tiempos[2] - tiempos[1]).toBeGreaterThanOrEqual(1900);
  await expect(page.getByRole("textbox")).toHaveValue(texto);
  await expect(page.getByRole("checkbox")).toBeChecked();
  await expect(page.getByRole("button", { name: "Reintentar explicación" })).toBeEnabled();
  await page.route(origen + "/api/explicar", r => r.fulfill({ headers, json: { secciones, avisos: [[]] } }));
  await page.getByRole("button", { name: "Reintentar explicación" }).click();
  await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
});

test("cancelar la espera impide otro envío y conserva el documento", async ({ page }) => {
  await simular(page);
  let llamadas = 0;
  await page.route(origen + "/api/explicar", r => {
    if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers });
    llamadas++;
    return r.fulfill({ status: 429, headers: { ...headers, "Retry-After": "5" }, json: { codigo: "ocupado" } });
  });
  await abrirRevision(page);
  await page.clock.install();
  await page.getByRole("button", { name: "Generar explicación" }).click();
  await page.getByRole("button", { name: "Cancelar espera" }).click();
  await page.clock.runFor(6000);
  expect(llamadas).toBe(1);
  await expect(page.getByRole("alert")).toHaveText("Se canceló la espera. Puedes reintentar cuando quieras.");
  await expect(page.getByRole("textbox")).toHaveValue(fuente);
});

test("Retry-After excesivo tiene tope de cinco segundos", async ({ page }) => {
  await simular(page);
  let llamadas = 0;
  await page.route(origen + "/api/explicar", r => {
    if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers });
    if (++llamadas === 1) return r.fulfill({ status: 429, headers: { ...headers, "Retry-After": "9999" },
      json: { codigo: "ocupado" } });
    return r.fulfill({ headers, json: { secciones, avisos: [[]] } });
  });
  await abrirRevision(page);
  await page.clock.install();
  await page.getByRole("button", { name: "Generar explicación" }).click();
  await expect(page.locator(".estado-etapa")).toContainText("Reintentando…");
  await page.clock.runFor(4900);
  expect(llamadas).toBe(1);
  await page.clock.runFor(200);
  await expect(page.locator(".lectura[lang=quy]")).toBeVisible();
  expect(llamadas).toBe(2);
});

for (const [codigo, estado, mensaje] of [
  ["limite_uso", 429, "Se alcanzó el límite temporal"],
  ["tiempo_inferencia", 504, "La operación tardó demasiado"],
  ["inferencia_incompleta", 502, "El modelo no terminó el resultado"],
  ["proveedor_no_disponible", 502, "El servicio de explicación no respondió"],
  ["servicio_no_disponible", 503, "Una parte del servicio no está disponible"],
] as const) {
  test(`ErrorEtapa conserva ${codigo} y no reintenta automáticamente`, async ({ page }) => {
    await simular(page);
    let llamadas = 0;
    await page.route(origen + "/api/explicar", r => {
      if (r.request().method() === "OPTIONS") return r.fulfill({ status: 204, headers });
      llamadas++;
      return r.fulfill({ status: estado, headers, json: { codigo, error: "Error simulado." } });
    });
    await page.goto("/");
    const resultado = await page.evaluate(async () => {
      // Importa el cliente real que sirve Vite; ningún proveedor real participa.
      const api = await import("/src/api.ts");
      try {
        await api.explicar([{ id: "documento", texto: "Taller ficticio." }], new AbortController().signal);
        return null;
      } catch (error) {
        const e = error as InstanceType<typeof api.ErrorEtapa>;
        return { nombre: e.name, codigo: e.codigo, estado: e.estado, etapa: e.etapa, mensaje: e.message };
      }
    });
    expect(resultado).toMatchObject({ nombre: "ErrorEtapa", codigo, estado, etapa: "explicar" });
    expect(resultado!.mensaje).toContain(mensaje);
    expect(llamadas).toBe(1);
  });
}

test("tiempo agotado del cliente expone codigo y mensaje sencillos", async ({ page }) => {
  await simular(page);
  await page.goto("/");
  const resultado = await page.evaluate(async () => {
    const api = await import("/src/api.ts");
    const original = AbortSignal.timeout;
    AbortSignal.timeout = () => AbortSignal.abort(new DOMException("Plazo simulado", "TimeoutError"));
    try {
      await api.traducir([], new AbortController().signal);
      return null;
    } catch (error) {
      const e = error as InstanceType<typeof api.ErrorEtapa>;
      return { nombre: e.name, codigo: e.codigo, etapa: e.etapa, mensaje: e.message };
    } finally { AbortSignal.timeout = original; }
  });
  expect(resultado).toMatchObject({ nombre: "ErrorEtapa", codigo: "tiempo_cliente", etapa: "traducir" });
  expect(resultado!.mensaje).toContain("La operación tardó demasiado");
});

test("un plazo durante la descarga del WAV también produce ErrorEtapa", async ({ page }) => {
  await simular(page);
  await page.goto("/");
  const resultado = await page.evaluate(async () => {
    const api = await import("/src/api.ts");
    const fetchOriginal = window.fetch;
    const timeoutOriginal = AbortSignal.timeout;
    AbortSignal.timeout = () => timeoutOriginal.call(AbortSignal, 30);
    window.fetch = async (_input, init) => new Response(new ReadableStream({
      start(controller) {
        const signal = init!.signal!;
        signal.addEventListener("abort", () => controller.error(signal.reason), { once: true });
        if (signal.aborted) controller.error(signal.reason);
      },
    }), { headers: { "Content-Type": "audio/wav" } });
    try {
      await api.generarAudio(["Salida ficticia."], new AbortController().signal);
      return null;
    } catch (error) {
      const e = error as InstanceType<typeof api.ErrorEtapa>;
      return { nombre: e.name, codigo: e.codigo, etapa: e.etapa };
    } finally {
      window.fetch = fetchOriginal;
      AbortSignal.timeout = timeoutOriginal;
    }
  });
  expect(resultado).toEqual({ nombre: "ErrorEtapa", codigo: "tiempo_cliente", etapa: "audio" });
});
