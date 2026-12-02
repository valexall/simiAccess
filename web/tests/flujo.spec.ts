import { expect, test } from "@playwright/test";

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
      expect(solicitud.postDataJSON()).toEqual({ secciones: espanol });
      if (!traducciones++) return ruta.fulfill({ status: 503, headers: encabezados, json: { error: "Intenta de nuevo." } });
      return ruta.fulfill({ headers: encabezados, json: { secciones: quechua } });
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
  await expect(page.locator(".lectura[lang=es] > p")).toHaveText(espanol);
  await page.getByRole("button", { name: "Reintentar traducción" }).click();
  await expect(page.locator(".lectura[lang=quy] > p")).toHaveText(quechua);
  const fuentes = page.locator("details.fuentes");
  await expect(fuentes).not.toHaveAttribute("open");
  await fuentes.locator("summary").click();
  await expect(fuentes.getByText(espanol[1])).toBeVisible();
  await expect(fuentes.locator("blockquote")).toHaveText([/Hay un taller de huertos\./, /Lleva tu DNI\./]);
  await page.getByRole("button", { name: "Escuchar en quechua" }).click();
  const enlace = page.getByRole("link", { name: "Descargar WAV" });
  await expect(enlace).toBeVisible();
  const descarga = page.waitForEvent("download");
  await enlace.click();
  expect((await descarga).suggestedFilename()).toBe("simiaccess-quechua.wav");
  await page.screenshot({ path: datos.outputPath("resultado-simulado.png"), fullPage: true });
});
