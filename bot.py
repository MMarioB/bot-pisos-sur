#!/usr/bin/env python3
"""
Bot diario de alquileres en la zona sur de Madrid.

Busca en la API oficial de Idealista pisos en alquiler con SOLO la cocina
equipada (resto sin amueblar), filtra por municipios/distritos del sur y
envía los anuncios nuevos por Telegram.

Fuentes de anuncios (se usan las que tengan credenciales):
  - API de Idealista:  IDEALISTA_API_KEY, IDEALISTA_API_SECRET
  - Alertas por email: GMAIL_USER, GMAIL_APP_PASSWORD
Avisos: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

Uso:
  python bot.py              # ejecución normal
  python bot.py --dry-run    # no envía a Telegram ni guarda; imprime por pantalla
  python bot.py --mock f.json  # usa una respuesta de la API guardada (pruebas)
  python bot.py --prueba-telegram  # solo envía un mensaje de prueba
  python bot.py --solo-correo  # no usa la API (para ejecuciones frecuentes)
  python bot.py --eml f.eml --dry-run  # prueba con un email guardado
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import os
import sys
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import requests
import yaml

import correo

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "config.yaml"
SEEN_FILE = ROOT / "seen.json"

TOKEN_URL = "https://api.idealista.com/oauth/token"
SEARCH_URL = "https://api.idealista.com/3.5/es/search"
DIAS_RECORDAR = 120  # olvida anuncios vistos hace más de N días


# ───────────────────────── utilidades ─────────────────────────
def norm(texto: str | None) -> str:
    """Minúsculas y sin tildes, para comparar nombres de zonas."""
    if not texto:
        return ""
    t = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in t if not unicodedata.combining(c)).lower().strip()


def env(nombre: str) -> str:
    valor = os.environ.get(nombre, "").strip()
    if not valor:
        sys.exit(f"Falta la variable de entorno {nombre}")
    return valor


def cargar_config() -> dict:
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return yaml.safe_load(f)


def cargar_vistos() -> dict[str, str]:
    if SEEN_FILE.exists():
        try:
            datos = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
            return datos if isinstance(datos, dict) else {}
        except json.JSONDecodeError:
            pass
    return {}


def guardar_vistos(vistos: dict[str, str]) -> None:
    limite = (date.today() - timedelta(days=DIAS_RECORDAR)).isoformat()
    vistos = {k: v for k, v in vistos.items() if v >= limite}
    SEEN_FILE.write_text(
        json.dumps(vistos, indent=0, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


# ───────────────────────── Idealista ─────────────────────────
def obtener_token(key: str, secret: str) -> str:
    cred = base64.b64encode(f"{key}:{secret}".encode()).decode()
    r = requests.post(
        TOKEN_URL,
        headers={
            "Authorization": f"Basic {cred}",
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        },
        data={"grant_type": "client_credentials", "scope": "read"},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def buscar(token: str, filtros: dict, busqueda: dict, pagina: int) -> dict:
    params = {
        "operation": "rent",
        "propertyType": "homes",
        "center": busqueda["centro"],
        "distance": busqueda["distancia"],
        "locale": "es",
        "maxItems": 50,
        "numPage": pagina,
        "order": "publicationDate",
        "sort": "desc",
        "furnished": filtros.get("amueblado") or "furnishedKitchen",
    }
    opcionales = {
        "maxPrice": filtros.get("precio_max"),
        "minPrice": filtros.get("precio_min"),
        "minSize": filtros.get("tamano_min"),
        "sinceDate": filtros.get("desde"),
    }
    params.update({k: v for k, v in opcionales.items() if v not in (None, "")})
    if filtros.get("habitaciones_min") is not None:
        n = int(filtros["habitaciones_min"])
        params["bedrooms"] = ",".join(str(i) for i in range(n, 5))

    r = requests.post(
        SEARCH_URL,
        headers={"Authorization": f"Bearer {token}"},
        data=params,
        timeout=30,
    )
    r.raise_for_status()
    return r.json()


def descargar_anuncios(cfg: dict) -> list[dict]:
    token = obtener_token(env("IDEALISTA_API_KEY"), env("IDEALISTA_API_SECRET"))
    anuncios: list[dict] = []
    for busqueda in cfg["busquedas"]:
        for pagina in range(1, int(cfg.get("paginas_max", 1)) + 1):
            datos = buscar(token, cfg["filtros"], busqueda, pagina)
            lista = datos.get("elementList", [])
            print(f"[{busqueda['nombre']}] página {pagina}: {len(lista)} anuncios "
                  f"(total {datos.get('total', '?')})")
            anuncios.extend(lista)
            if pagina >= int(datos.get("totalPages", 1) or 1):
                break
            time.sleep(1)
    return anuncios


# ───────────────────────── filtros propios ─────────────────────────
def en_zona_sur(a: dict, cfg: dict) -> bool:
    if a.get("origen") == "correo":
        return True  # la zona ya la define tu búsqueda guardada en Idealista
    municipios = {norm(m) for m in cfg.get("municipios", [])}
    distritos = {norm(d) for d in cfg.get("distritos_madrid", [])}
    muni = norm(a.get("municipality"))
    if muni == "madrid":
        return norm(a.get("district")) in distritos
    return muni in municipios


def cumple_filtros(a: dict, cfg: dict) -> bool:
    """Precio y habitaciones (la API ya los aplica; para los emails lo hacemos aquí)."""
    f = cfg.get("filtros", {})
    precio, hab = a.get("price"), a.get("rooms")
    if f.get("precio_max") and precio and precio > f["precio_max"]:
        return False
    if f.get("precio_min") and precio and precio < f["precio_min"]:
        return False
    if f.get("habitaciones_min") and hab is not None and hab < f["habitaciones_min"]:
        return False
    if f.get("tamano_min") and a.get("size") and a["size"] < f["tamano_min"]:
        return False
    return True


def parece_amueblado(a: dict, cfg: dict) -> bool:
    texto = norm(a.get("description"))
    return any(norm(frase) in texto for frase in cfg.get("excluir_si_contiene", []))


# ───────────────────────── Telegram ─────────────────────────
def formatear(a: dict) -> str:
    e = html.escape
    zona = a.get("district") or ""
    if a.get("municipality") and norm(a.get("municipality")) != norm(zona):
        zona = f"{zona}, {a['municipality']}" if zona else a["municipality"]

    detalles = []
    if a.get("size"):
        detalles.append(f"{a['size']:.0f} m²")
    if a.get("rooms") is not None:
        detalles.append(f"{a['rooms']} hab")
    if a.get("bathrooms") is not None:
        detalles.append(f"{a['bathrooms']} baños")
    if a.get("floor"):
        detalles.append(f"planta {a['floor']}")
    if a.get("hasLift"):
        detalles.append("ascensor")
    if (a.get("parkingSpace") or {}).get("hasParkingSpace"):
        detalles.append("garaje")
    if a.get("detalles_txt"):
        detalles = [a["detalles_txt"]]

    precio = a.get("price")
    precio_txt = f"{precio:,.0f} €/mes".replace(",", ".") if precio else "Precio ?"
    lineas = [
        f"🏠 <b>{e(precio_txt)}</b> · {e(zona)}",
        e(a.get("address") or ""),
        e(" · ".join(detalles)),
        "🍳 Solo cocina equipada" if a.get("solo_cocina", True) else "",
    ]
    desc = (a.get("description") or "").strip()
    if desc:
        lineas.append(f"\n<i>{e(desc[:400])}{'…' if len(desc) > 400 else ''}</i>")
    lineas.append(f'\n<a href="{e(a.get("url", ""))}">Ver en Idealista</a>')
    return "\n".join(l for l in lineas if l)


def enviar_telegram(texto: str, foto: str | None = None) -> None:
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    base = f"https://api.telegram.org/bot{token}"
    if foto and len(texto) <= 1024:
        r = requests.post(f"{base}/sendPhoto", data={
            "chat_id": chat, "photo": foto, "caption": texto, "parse_mode": "HTML",
        }, timeout=30)
        if r.ok:
            return
    r = requests.post(f"{base}/sendMessage", data={
        "chat_id": chat, "text": texto, "parse_mode": "HTML",
        "disable_web_page_preview": "false",
    }, timeout=30)
    r.raise_for_status()


# ───────────────────────── main ─────────────────────────
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="No envía a Telegram ni guarda vistos")
    ap.add_argument("--mock", help="Fichero JSON con una respuesta de la API")
    ap.add_argument("--eml", help="Fichero .eml de una alerta de Idealista (pruebas)")
    ap.add_argument("--solo-correo", action="store_true",
                    help="No consulta la API (ahorra cuota en ejecuciones frecuentes)")
    ap.add_argument("--prueba-telegram", action="store_true",
                    help="Solo envía un mensaje de prueba a Telegram")
    args = ap.parse_args()

    if args.prueba_telegram:
        enviar_telegram("✅ <b>Bot de pisos zona sur conectado.</b>\n"
                        "Aquí te llegarán los pisos nuevos.")
        print("Mensaje de prueba enviado")
        return

    cfg = cargar_config()
    anuncios: list[dict] = []
    if args.mock or args.eml:
        if args.mock:
            anuncios += json.loads(Path(args.mock).read_text(encoding="utf-8"))["elementList"]
        if args.eml:
            anuncios += correo.anuncios_de_eml(Path(args.eml).read_bytes())
    else:
        hay_api = bool(os.environ.get("IDEALISTA_API_KEY", "").strip())
        hay_correo = bool(os.environ.get("GMAIL_APP_PASSWORD", "").strip())
        if hay_api and not args.solo_correo:
            anuncios += descargar_anuncios(cfg)
        if hay_correo:
            anuncios += correo.leer_gmail()
        if not hay_api and not hay_correo:
            print("No hay credenciales ni de la API de Idealista ni de Gmail: nada que hacer.")
            return

    vistos = cargar_vistos()
    hoy = date.today().isoformat()
    nuevos, fuera_zona, amueblados = [], 0, 0
    ids_lote: set[str] = set()
    for a in anuncios:
        pid = str(a.get("propertyCode"))
        if pid in vistos or pid in ids_lote:
            continue
        ids_lote.add(pid)
        if not en_zona_sur(a, cfg) or not cumple_filtros(a, cfg):
            fuera_zona += 1
            continue
        if parece_amueblado(a, cfg):
            amueblados += 1
            continue
        nuevos.append(a)

    print(f"Descargados: {len(anuncios)} · nuevos válidos: {len(nuevos)} · "
          f"fuera de zona/filtros: {fuera_zona} · descartados por texto: {amueblados}")

    nuevos.sort(key=lambda a: a.get("price") or 0)
    tope = int(cfg.get("avisos_max", 40))
    enviados = 0
    for a in nuevos[:tope]:
        texto = formatear(a)
        if args.dry_run:
            print("─" * 60 + "\n" + texto)
        else:
            try:
                enviar_telegram(texto, a.get("thumbnail"))
            except requests.RequestException as ex:
                print(f"Error enviando {a.get('propertyCode')}: {ex}")
                continue  # no lo marcamos como visto: se reintenta mañana
            time.sleep(1.2)  # límite de Telegram
        vistos[str(a.get("propertyCode"))] = hoy
        enviados += 1

    if len(nuevos) > tope and not args.dry_run:
        enviar_telegram(f"…y {len(nuevos) - tope} anuncios más. "
                        "Llegarán en la próxima ejecución.")

    # los descartados también se marcan como vistos para no reevaluarlos
    for a in anuncios:
        pid = str(a.get("propertyCode"))
        if pid not in vistos and a not in nuevos:
            vistos[pid] = hoy

    if not args.dry_run:
        guardar_vistos(vistos)
    print(f"Avisos enviados: {enviados}")


if __name__ == "__main__":
    main()
