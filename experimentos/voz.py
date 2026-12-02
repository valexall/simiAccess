"""Prueba exploratoria original de MMS-TTS con IPython."""

import re
import scipy.io.wavfile
import torch
from IPython.display import Audio, display
from transformers import AutoTokenizer, VitsModel

model_id = "facebook/mms-tts-quy"
tokenizer = AutoTokenizer.from_pretrained(model_id)
model = VitsModel.from_pretrained(model_id)

# 1. Ver qué letras/caracteres REALMENTE conoce el modelo
vocabulario = list(tokenizer.get_vocab().keys())
print("Caracteres aceptados por el modelo:", sorted(vocabulario))

# 2. Frase realista de un trámite (con siglas, números, nombres y préstamos)
tramite_crudo = (
    "RENIECpa internetnintakama yanapakuyninqa, ima urapas DNI electrónico (DNIe) ruwachikusqayki imayna kasqanta qawanaykipaqmi (chaskisqaykimanta huk killakamapas). DNI yupayniykita utaq mañakuy yupayniykita qillqaspa Consultar nisqapi ñitiykullay. Kay llikapiqa kaykunatam qawachisunki: Iniciado (chayraq yaykuptin), En proceso (1-manta 6-kama ñawpariptin), En agencia (100 % tukurquptinña, hurqunaykipaqña), Entregado (hurquruptiykiña), utaq Observado / Anulado (sasachakuy kaptin; chaypaqqa Renata WEB nisqawan utaq (01) 315-2700 yupayman qayaspa rimanakuy). Chaymantapas, kunanqa DNI electrónico nisqallatañam hurquchinku, punta kaq DNIe ruwachikunapaq campañataq 2026 watapi 31 diciembre killakamam kachkan."
    "chaymanta trámite ruwanaykipaq 25 soles paganki ventanilla 3 nisqapi."
)


# 3. Función básica de normalización fonética para quechua chanka (quy)
def normalizar_para_mms(texto):
  texto = texto.lower()
  # Adaptar préstamos y siglas a cómo suenan en alfabeto chanka (a, ch, h, i, k, l, ll, m, n, ñ, p, q, r, s, t, u, w, y)
  reemplazos = {
      "dni": "di ini i",
      "maría": "mariya",
      "quispe": "kispi",
      "señora": "siñura",
      "trámite": "tramiti",
      "soles": "sulis",
      "ventanilla": "bintanilla",
      "45891234": "tawa pichqa pusaq isqun huk iskay kimsa tawa",
      "25": "iskay chunka pichqayuq",
      "3": "kimsa",
  }
  for orig, fonetico in reemplazos.items():
    texto = texto.replace(orig, fonetico)
  # Eliminar signos que el modelo no lee
  texto = re.sub(r"[^a-zñ\s\.\,\?]", "", texto)
  return texto


tramite_limpio = normalizar_para_mms(tramite_crudo)

# 4. Mostrar qué pierde el modelo en el texto crudo vs el limpio
tokens_crudos = tokenizer.tokenize(tramite_crudo.lower())
print("\nLo que el modelo REALMENTE lee (crudo):", "".join(tokens_crudos))
print("Lo que el modelo REALMENTE lee (limpio):", tramite_limpio)

# 5. Generar ambos audios para comparar errores
for etiqueta, frase in [("Crudo", tramite_crudo), ("Limpio", tramite_limpio)]:
  inputs = tokenizer(frase, return_tensors="pt")
  with torch.no_grad():
    waveform = model(**inputs).waveform.squeeze().cpu().numpy()

  archivo = f"tramite_{etiqueta.lower()}.wav"
  scipy.io.wavfile.write(archivo, rate=model.config.sampling_rate, data=waveform)
  print(f"\n--- Audio: {etiqueta} ---")
  display(Audio(archivo))
