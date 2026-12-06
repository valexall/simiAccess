"""Prueba manual de concurrencia. No imprime cuerpos ni sigue redirecciones."""

import argparse
import asyncio
from collections import Counter
from time import perf_counter
from urllib.parse import urlsplit

import httpx


async def probar(url, cantidad, metodo="GET", timeout=30):
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False,
                                 limits=httpx.Limits(max_connections=cantidad), trust_env=False) as cliente:
        inicio = asyncio.Event()

        async def solicitud():
            await inicio.wait()
            antes = perf_counter()
            try:
                # POST usa texto ficticio fijo; para comprobar /api/extraer local.
                respuesta = await cliente.request(metodo, url, content=b"Prueba de concurrencia." if metodo == "POST" else None,
                    headers={"Content-Type": "text/plain"} if metodo == "POST" else {})
                codigo = str(respuesta.status_code)
            except httpx.HTTPError as error:
                codigo = type(error).__name__
            return codigo, perf_counter() - antes

        tareas = [asyncio.create_task(solicitud()) for _ in range(cantidad)]
        inicio.set()
        return await asyncio.gather(*tareas)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("-n", "--solicitudes", type=int, default=2)
    parser.add_argument("--metodo", choices=["GET", "POST"], default="GET")
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    url = urlsplit(args.url)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
        parser.error("Usa una URL HTTP/HTTPS sin credenciales.")
    if not 1 <= args.solicitudes <= 1000 or args.timeout <= 0:
        parser.error("Usa entre 1 y 1000 solicitudes y timeout positivo.")
    if url.hostname not in ("localhost", "127.0.0.1"):
        print("Destino no local. Ejecutar solo con autorización del responsable del servidor.")
        if input("Escribe CONFIRMAR para iniciar: ").strip() != "CONFIRMAR":
            print("Cancelado.")
            return
    resultados = asyncio.run(probar(args.url, args.solicitudes, args.metodo, args.timeout))
    for codigo, cantidad in sorted(Counter(codigo for codigo, _ in resultados).items()):
        print(f"{codigo}: {cantidad}")
    tiempos = [tiempo for _, tiempo in resultados]
    print(f"Solicitudes: {len(tiempos)}; mínimo={min(tiempos):.3f}s; media={sum(tiempos)/len(tiempos):.3f}s; máximo={max(tiempos):.3f}s")


if __name__ == "__main__":
    main()
