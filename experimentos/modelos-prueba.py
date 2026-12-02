"""Comparación exploratoria original de NLLB y QnIA."""
import torch
import gc
import time
from transformers import NllbTokenizer, AutoModelForSeq2SeqLM

# Verificar GPU
if not torch.cuda.is_available():
    raise RuntimeError("PyTorch no detecta una GPU compatible con CUDA")

device = "cuda"

print("GPU:", torch.cuda.get_device_name(0))

# Modelos que vamos a probar
modelos = [
    {
        "nombre": "NLLB-200",
        "id": "facebook/nllb-200-distilled-600M",
        "idioma": "quy_Latn"
    },
    {
        "nombre": "QnIA",
        "id": "pollitoconpapass/QnIA-translation-model",
        "idioma": "quz_Latn"
    }
]

# Textos de prueba
textos = [
    "Buenos días. ¿Cómo estás?",
    "Mi madre está preparando la comida.",
    "Debes presentar tu documento de identidad.",
    "Tome una tableta cada ocho horas durante cinco días.",
    "No tome este medicamento con el estómago vacío.",
    "Debe pagar 50 soles antes del viernes."
]

resultados = {}

for config in modelos:

    nombre = config["nombre"]
    model_id = config["id"]
    idioma = config["idioma"]

    print("\nCargando modelo:", nombre)

    tokenizer = NllbTokenizer.from_pretrained(
        model_id,
        src_lang="spa_Latn"
    )

    model = AutoModelForSeq2SeqLM.from_pretrained(
        model_id
    ).to(device)

    model.eval()

    # QnIA utiliza un token de idioma personalizado
    if idioma not in tokenizer.additional_special_tokens:
        tokenizer.add_special_tokens(
            {"additional_special_tokens": [idioma]},
            replace_additional_special_tokens=False
        )

    idioma_id = tokenizer.convert_tokens_to_ids(idioma)

    # Verificar compatibilidad del token
    if (
        idioma_id == tokenizer.unk_token_id
        or idioma_id >= model.get_input_embeddings().num_embeddings
    ):
        raise ValueError(f"Token incompatible: {idioma}")

    resultados[nombre] = []

    for texto in textos:

        inputs = tokenizer(
            texto,
            return_tensors="pt",
            truncation=True,
            max_length=512
        ).to(device)

        torch.cuda.synchronize()
        inicio = time.perf_counter()

        with torch.inference_mode():
            output = model.generate(
                **inputs,
                forced_bos_token_id=idioma_id,
                max_new_tokens=128,
                num_beams=4
            )

        torch.cuda.synchronize()
        duracion = time.perf_counter() - inicio

        traduccion = tokenizer.decode(
            output[0],
            skip_special_tokens=True
        )

        resultados[nombre].append(traduccion)

        print("\nEspañol:", texto)
        print("Quechua:", traduccion)
        print(f"Tiempo: {duracion:.2f} segundos")

    # Liberar memoria de la GPU
    del model, tokenizer, inputs, output
    gc.collect()
    torch.cuda.empty_cache()


# Comparación final
print("\n" + "=" * 60)
print("COMPARACIÓN DE TRADUCCIONES")
print("=" * 60)

for i, texto in enumerate(textos):
    print("\nEspañol:", texto)
    print("NLLB-200:", resultados["NLLB-200"][i])
    print("QnIA:    ", resultados["QnIA"][i])
    print("-" * 60)
