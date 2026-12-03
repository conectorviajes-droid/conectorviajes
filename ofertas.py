#!/usr/bin/env python3
"""Busca ofertas de vuelos reales (Travelpayouts) y escribe ofertas.json.
Lo ejecuta GitHub Actions cada 6 horas (.github/workflows/ofertas.yml)."""
import json, os, sys, datetime, urllib.request, urllib.parse
AQUI = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(AQUI, "conector-web")
MARKER = "809229"
SITIO = "85f3691a-23eb-4f62-9d45-1b712afb16aa"

# Ciudades de salida del mundo (las arma generar_mapas.py en origenes.json)
ORIGENES = json.load(open(os.path.join(AQUI, "origenes.json"), encoding="utf-8"))


def log(*a):
    print(datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), *a, flush=True)


def claves():
    c = {}
    with open(os.path.join(AQUI, "claves.txt")) as f:
        for linea in f:
            if "=" in linea and not linea.strip().startswith("#"):
                k, v = linea.strip().split("=", 1)
                c[k.strip()] = v.strip()
    return c


def get_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "conector-ofertas"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def destinos_de_la_pagina():
    """Códigos de vuelo de los destinos que tienen foto y guía en la página."""
    html = open(os.path.join(AQUI, "index.html"), encoding="utf-8").read()
    import re
    m = re.search(r"const VUELO = (\{.*?\});", html)
    vuelo = json.loads(re.sub(r"([A-Z]{3}):", r'"\1":', m.group(1))) if m else {}
    return set(vuelo.values()) | set(vuelo.keys())


def nombres_ciudades():
    try:
        datos = get_json("https://api.travelpayouts.com/data/es/cities.json")
        return {c["code"]: ((c.get("name") or c.get("name_translations", {}).get("en") or c["code"]), c.get("country_code", "")) for c in datos}
    except Exception as e:
        log("sin nombres de ciudades:", e)
        return {}


def buscar(origen, token):
    q = urllib.parse.urlencode({
        "origin": origen, "currency": "usd", "one_way": "false", "unique": "true",
        "sorting": "price", "limit": 300, "page": 1, "market": ORIGENES[origen]["p"].lower(),
    })
    url = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates?" + q
    return get_json(url, {"X-Access-Token": token, "User-Agent": "conector-ofertas"}).get("data", [])


def paises_es():
    """Nombre en castellano de cada país (AR -> Argentina)."""
    try:
        return {c["code"]: c.get("name") or c["code"] for c in get_json("https://api.travelpayouts.com/data/es/countries.json")}
    except Exception as e:
        log("sin nombres de países:", e)
        return {}


def tasas():
    """Valor del dólar en cada moneda (se actualiza una vez por día en la fuente)."""
    try:
        r = get_json("https://open.er-api.com/v6/latest/USD")["rates"]
        return {k: round(v, 6) for k, v in r.items()}
    except Exception as e:
        log("sin tasas de cambio:", e)
        return {}


def armar(token):
    conocidos = destinos_de_la_pagina()
    ciudades = nombres_ciudades()
    salida = {"actualizado": datetime.datetime.now(datetime.timezone.utc).isoformat(), "moneda": "USD", "tasas": tasas(),
              "paises": paises_es(), "origenes": {}}
    hoy = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    import time
    for cod, info in ORIGENES.items():
        nombre = info["n"]
        time.sleep(0.3)
        try:
            filas = buscar(cod, token)
        except Exception as e:
            log("error buscando", cod, e)
            continue
        ofertas = []
        for f in filas:
            d = f.get("destination")
            if not d or d == cod or not f.get("price") or (f.get("departure_at") or "")[:10] < hoy:
                continue
            link = "https://www.aviasales.com" + f.get("link", "")
            link += ("&" if "?" in link else "?") + "marker=" + MARKER
            ofertas.append({
                "d": d, "ciudad": ciudades.get(d, (d, ""))[0], "precio": int(round(f["price"])),
                "ida": f.get("departure_at", "")[:10], "vuelta": (f.get("return_at") or "")[:10],
                "escalas": f.get("transfers", 0), "aerolinea": f.get("airline", ""),
                "link": link, "conocido": d in conocidos,
                "afuera": ciudades.get(d, ("", "?"))[1] != ciudades.get(cod, ("", "!"))[1],
                "pp": ciudades.get(d, ("", ""))[1],
            })
        # todos los destinos (uno por ciudad, el más barato), para "¿A dónde puedo ir?" agrupado por país
        vistos, todas = set(), []
        for o in sorted(ofertas, key=lambda o: o["precio"]):
            if o["d"] in vistos:
                continue
            vistos.add(o["d"])
            todas.append({k: o[k] for k in ("d", "ciudad", "precio", "ida", "vuelta", "escalas", "pp")})
        # mezcla: hasta 10 viajes al exterior y 6 dentro del país; primero los que tienen foto
        orden = lambda o: (not o["conocido"], o["precio"])
        afuera = sorted([o for o in ofertas if o["afuera"]], key=orden)[:10]
        adentro = sorted([o for o in ofertas if not o["afuera"]], key=orden)[:16 - len(afuera)]
        ofertas = sorted(afuera + adentro, key=lambda o: o["precio"])
        for o in ofertas:
            o.pop("conocido", None); o.pop("afuera", None)
        if ofertas:
            salida["origenes"][cod] = {"nombre": nombre, "pais": info["p"], "ofertas": ofertas, "todas": todas}
        log(cod, len(ofertas), "ofertas")
    return salida




if __name__ == "__main__":
    datos = armar(os.environ["TRAVELPAYOUTS_TOKEN"])
    if not datos["origenes"]:
        log("no llegaron ofertas; se dejan los archivos anteriores")
        sys.exit(0)
    carpeta = os.path.join(AQUI, "ofertas")
    os.makedirs(carpeta, exist_ok=True)
    for cod, og in datos["origenes"].items():
        with open(os.path.join(carpeta, cod + ".json"), "w", encoding="utf-8") as f:
            json.dump(og, f, ensure_ascii=False, separators=(",", ":"))
    indice = {"actualizado": datos["actualizado"], "moneda": "USD", "tasas": datos["tasas"], "paises": datos["paises"],
              "origenes": {c: og["nombre"] for c, og in datos["origenes"].items()},
              "pais_origen": {c: og["pais"] for c, og in datos["origenes"].items()}}
    with open(os.path.join(carpeta, "index.json"), "w", encoding="utf-8") as f:
        json.dump(indice, f, ensure_ascii=False, separators=(",", ":"))
    log("ofertas actualizadas:", len(datos["origenes"]), "ciudades")
    import paginas  # páginas "Vuelos baratos desde X" + sitemap.xml
    paginas.main()
