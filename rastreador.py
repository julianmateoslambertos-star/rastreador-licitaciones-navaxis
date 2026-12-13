#!/usr/bin/env python3
"""
Rastreador de licitaciones de NAVAXIS SUB S.L.

Descarga los datos abiertos oficiales de la Plataforma de Contratación del Sector
Público (ficheros ATOM de sindicación, que incluyen también las plataformas
autonómicas agregadas y los contratos menores) y el sumario del BOE, filtra por
sector (CPV + palabras clave) y por zona (Murcia, Alicante, Almería) y guarda:

  datos/abiertas.json        todas las licitaciones del sector con plazo abierto
  datos/menores.json         contratos menores del sector de los últimos 60 días
  datos/novedades/AAAA-MM-DD.json   lo nuevo o modificado en cada ejecución
  NOVEDADES.md               resumen legible de la última ejecución
  pliegos/<expediente>/      PCAP, PPT y demás documentos descargados

Solo usa la biblioteca estándar de Python (3.9+).
Uso:  python3 rastreador.py [--desde AAAA-MM-DD] [--sin-pliegos] [--fichero-prueba ruta.atom]
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent
DATOS = RAIZ / "datos"
PLIEGOS = RAIZ / "pliegos"
MADRID = ZoneInfo("Europe/Madrid")
UA = "NavaxisRastreadorLicitaciones/1.1 (datos abiertos; +https://github.com/julianmateoslambertos-star/rastreador-licitaciones-navaxis)"
PAUSA_PLACSP = 3  # segundos entre peticiones a la Plataforma
_ultima_peticion = {"t": 0.0}
AHORA = dt.datetime.now(MADRID)


# --------------------------------------------------------------------------- utilidades

def norm(texto: str | None) -> str:
    """Minúsculas, sin tildes y con espacios normalizados."""
    if not texto:
        return ""
    t = unicodedata.normalize("NFKD", texto)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t.lower()).strip()


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def hijos(el, nombre):
    return [c for c in el if local(c.tag) == nombre]


def hijo(el, nombre):
    for c in el:
        if local(c.tag) == nombre:
            return c
    return None


def todos(el, nombre):
    return [d for d in el.iter() if local(d.tag) == nombre]


def texto(el, *ruta):
    cur = el
    for paso in ruta:
        if cur is None:
            return None
        cur = hijo(cur, paso)
    return cur.text.strip() if cur is not None and cur.text else None


class Bloqueado(RuntimeError):
    pass


def descargar(url: str, intentos: int = 4, aceptar: str | None = None, timeout: int = 90) -> bytes:
    """Descarga con reintentos. A la Plataforma de Contratación se le pide con pausa entre peticiones
    y, si su cortafuegos (WAF) rechaza la petición, se espera y se reintenta pocas veces."""
    es_placsp = "contrataciondel" in url
    ultimo = None
    for i in range(intentos):
        if es_placsp:
            espera = PAUSA_PLACSP - (time.time() - _ultima_peticion["t"])
            if espera > 0:
                time.sleep(espera)
            _ultima_peticion["t"] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **({"Accept": aceptar} if aceptar else {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                datos = r.read()
            if es_placsp and b"Web Application Firewall" in datos[:600]:
                ultimo = Bloqueado("el cortafuegos (WAF) de la Plataforma rechazó la petición")
                print(f"  bloqueo del WAF en {url} (intento {i + 1}); esperando", file=sys.stderr)
                time.sleep(60 * (i + 1))
                continue
            return datos
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            ultimo = e
            time.sleep(3 * (i + 1))
    if isinstance(ultimo, Bloqueado):
        raise Bloqueado(f"{ultimo} ({url})")
    raise RuntimeError(f"No se pudo descargar {url}: {ultimo}")


def parse_fecha(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    s = s.strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d"):
        try:
            d = dt.datetime.fromisoformat(s) if fmt is None else dt.datetime.strptime(s[:10], fmt)
            if d.tzinfo is None:
                d = d.replace(tzinfo=MADRID)
            return d
        except ValueError:
            continue
    return None


def slug(s: str) -> str:
    s = norm(s)
    s = re.sub(r"[^a-z0-9._-]+", "-", s).strip("-")
    return s[:80] or "sin-expediente"


def importe(el) -> float | None:
    if el is None or not el.text:
        return None
    try:
        return float(el.text)
    except ValueError:
        return None


# --------------------------------------------------------------------------- lectura de ATOM (PLACSP)

def leer_entradas_atom(contenido: bytes):
    """Devuelve (lista_entradas, url_siguiente)."""
    raiz = ET.fromstring(contenido)
    siguiente = None
    for l in hijos(raiz, "link"):
        if l.get("rel") == "next":
            siguiente = l.get("href")
    entradas = []
    for e in raiz:
        n = local(e.tag)
        if n == "entry":
            entradas.append(extraer_entrada(e))
        elif n == "deleted-entry":
            entradas.append({"id": e.get("ref"), "borrada": True, "actualizada": e.get("when")})
    return entradas, siguiente


def extraer_entrada(e) -> dict:
    d = {
        "id": texto(e, "id"),
        "titulo": texto(e, "title"),
        "resumen": texto(e, "summary"),
        "actualizada": texto(e, "updated"),
        "enlace": None,
    }
    for l in hijos(e, "link"):
        if l.get("href"):
            d["enlace"] = l.get("href")
            break
    cfs = next(iter(todos(e, "ContractFolderStatus")), None)
    if cfs is None:
        return d

    d["expediente"] = texto(cfs, "ContractFolderID")
    d["estado"] = texto(cfs, "ContractFolderStatusCode")

    # Órgano de contratación y su dirección
    lcp = hijo(cfs, "LocatedContractingParty")
    nombres_org, ciudad, cp = [], None, None
    if lcp is not None:
        for pn in todos(lcp, "PartyName"):
            n = texto(pn, "Name")
            if n:
                nombres_org.append(n)
        party = hijo(lcp, "Party")
        if party is not None:
            pa = hijo(party, "PostalAddress")
            if pa is not None:
                ciudad = texto(pa, "CityName")
                cp = texto(pa, "PostalZone")
    d["organo"] = nombres_org[0] if nombres_org else None
    d["organos_jerarquia"] = nombres_org
    d["organo_ciudad"] = ciudad
    d["organo_cp"] = cp

    # Proyecto (objeto, tipo, importes, CPV, lugar)
    pp = hijo(cfs, "ProcurementProject")
    if pp is not None:
        d["objeto"] = texto(pp, "Name")
        d["tipo_contrato"] = texto(pp, "TypeCode")
        ba = hijo(pp, "BudgetAmount")
        if ba is not None:
            d["valor_estimado"] = importe(hijo(ba, "EstimatedOverallContractAmount"))
            d["presupuesto_con_iva"] = importe(hijo(ba, "TotalAmount"))
            d["presupuesto_sin_iva"] = importe(hijo(ba, "TaxExclusiveAmount"))
        dur = hijo(pp, "PlannedPeriod")
        if dur is not None:
            dm = hijo(dur, "DurationMeasure")
            if dm is not None and dm.text:
                d["duracion"] = f"{dm.text} {dm.get('unitCode', '')}".strip()
    d["cpv"] = sorted({c.text.strip() for c in todos(cfs, "ItemClassificationCode") if c.text})
    d["nuts"] = sorted({c.text.strip() for c in todos(cfs, "CountrySubentityCode") if c.text})
    d["lugar"] = sorted({c.text.strip() for c in todos(cfs, "CountrySubentity") if c.text})
    d["lotes"] = [texto(l, "ProcurementProject", "Name") or texto(l, "ID") for l in hijos(cfs, "ProcurementProjectLot")]

    # Proceso: procedimiento y plazo
    tp = hijo(cfs, "TenderingProcess")
    if tp is not None:
        d["procedimiento"] = texto(tp, "ProcedureCode")
        dl = hijo(tp, "TenderSubmissionDeadlinePeriod")
        if dl is not None:
            fecha, hora = texto(dl, "EndDate"), texto(dl, "EndTime")
            if fecha:
                d["fin_plazo"] = f"{fecha[:10]}T{(hora or '23:59:59')[:8]}"

    # Documentos (pliegos)
    docs = []
    for tipo, etiqueta in (("LegalDocumentReference", "PCAP"), ("TechnicalDocumentReference", "PPT"),
                           ("AdditionalDocumentReference", "OTRO"), ("GeneralDocument", "OTRO")):
        for ref in todos(cfs, tipo):
            uri = next((u.text.strip() for u in todos(ref, "URI") if u.text), None)
            if uri:
                docs.append({"tipo": etiqueta, "nombre": texto(ref, "ID") or etiqueta, "url": uri})
    d["documentos"] = docs
    return d


class TiempoAgotado(Exception):
    pass


def meses_entre(desde: dt.datetime, hasta: dt.datetime):
    y, m = desde.year, desde.month
    while (y, m) <= (hasta.year, hasta.month):
        yield f"{y:04d}{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def entradas_zip_mensual(fuente: dict, desde: dt.datetime):
    """Lee el fichero mensual comprimido (publicado por Hacienda para descargas masivas)."""
    import tempfile
    import zipfile
    for mes in meses_entre(desde, AHORA):
        url = fuente["url"].replace(".atom", f"_{mes}.zip")
        print(f"  {fuente['nombre']}: descargando fichero mensual {mes}", file=sys.stderr)
        datos = descargar(url, intentos=3, timeout=600)
        with tempfile.TemporaryFile() as tmp:
            tmp.write(datos)
            del datos
            tmp.seek(0)
            with zipfile.ZipFile(tmp) as z:
                nombres = [n for n in z.namelist() if n.endswith(".atom")]
                for n in nombres:
                    entradas, _ = leer_entradas_atom(z.read(n))
                    for en in entradas:
                        act = parse_fecha(en.get("actualizada"))
                        if act and act < desde:
                            continue
                        en["fuente"] = fuente["nombre"]
                        yield en
                print(f"  {fuente['nombre']}: {mes} leído ({len(nombres)} ficheros)", file=sys.stderr)


def entradas_fuente(fuente: dict, desde: dt.datetime, max_paginas: int, fichero_prueba: str | None, limite: float | None,
                    dias_para_zip: int = 2):
    """Si hay que mirar más de 'dias_para_zip' días atrás, usa los ficheros mensuales (pocas descargas)
    y solo pide en directo las páginas de hoy y ayer."""
    if fichero_prueba:
        yield from recorrer_fuente(fuente, desde, max_paginas, fichero_prueba, limite)
        return
    inicio_vivo = desde
    if AHORA - desde > dt.timedelta(days=dias_para_zip):
        yield from entradas_zip_mensual(fuente, desde)
        inicio_vivo = max(desde, (AHORA - dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0))
    yield from recorrer_fuente(fuente, inicio_vivo, max_paginas, None, limite)


def recorrer_fuente(fuente: dict, desde: dt.datetime, max_paginas: int, fichero_prueba: str | None = None,
                    limite: float | None = None):
    """Recorre las páginas de un feed hasta llegar a entradas anteriores a 'desde'.
    Si se alcanza el límite de tiempo o de páginas, lanza TiempoAgotado al final (lo leído ya se ha entregado)."""
    url = fuente["url"]
    paginas = 0
    while url and paginas < max_paginas:
        if limite and time.time() > limite:
            print(f"  {fuente['nombre']}: tiempo agotado tras {paginas} páginas", file=sys.stderr)
            raise TiempoAgotado(f"revisión parcial: tiempo agotado tras {paginas} páginas")
        contenido = Path(fichero_prueba).read_bytes() if fichero_prueba else descargar(url)
        try:
            entradas, siguiente = leer_entradas_atom(contenido)
        except ET.ParseError as e:
            raise RuntimeError(f"respuesta no válida en la página {paginas + 1} ({len(contenido)} bytes): "
                               f"{contenido[:200].decode('utf-8', 'replace')!r}") from e
        paginas += 1
        if not entradas:
            raise RuntimeError(f"página {paginas} sin licitaciones ({len(contenido)} bytes, siguiente={'sí' if siguiente else 'no'}): "
                               f"{contenido[:200].decode('utf-8', 'replace')!r}")
        if paginas == 1:
            fechas = sorted(filter(None, (parse_fecha(e.get('actualizada')) for e in entradas)))
            if fechas:
                print(f"  {fuente['nombre']}: 1.ª página con {len(entradas)} entradas, del {fechas[0]:%d/%m %H:%M} al {fechas[-1]:%d/%m %H:%M}"
                      f", enlace a la siguiente: {'sí' if siguiente else 'NO'}", file=sys.stderr)
        mas_antiguas = 0
        for en in entradas:
            act = parse_fecha(en.get("actualizada"))
            if act and act < desde:
                mas_antiguas += 1
                continue
            en["fuente"] = fuente["nombre"]
            yield en
        if fichero_prueba or (entradas and mas_antiguas == len(entradas)):
            break
        if not siguiente:
            raise RuntimeError(f"la página {paginas} no enlaza con páginas anteriores y aún no se ha llegado a la fecha de inicio")
        url = siguiente
    print(f"  {fuente['nombre']}: {paginas} página(s) leídas", file=sys.stderr)
    if url and paginas >= max_paginas and not fichero_prueba:
        raise TiempoAgotado(f"revisión parcial: alcanzado el máximo de {max_paginas} páginas")


# --------------------------------------------------------------------------- filtros

class Filtro:
    def __init__(self, cfg: dict):
        z = cfg["zona"]
        self.nuts = tuple(z["nuts_prefijos"])
        self.cps = tuple(z["codigos_postales_prefijos"])
        self.municipios = [norm(m) for m in z["municipios"]]
        self.organismos = [norm(o) for o in z["organismos_que_actuan_en_zona"]]
        self.cpv = cfg["cpv_prefijos"]
        # "=palabra" busca la palabra completa (p. ej. "=rov" no debe coincidir con "Rovira")
        self.kw = [(norm(k.lstrip("=")), k.startswith("=")) for k in cfg["palabras_clave"]]
        self.excluir = [norm(k) for k in cfg["palabras_excluir"]]

    def sector(self, d: dict):
        motivos = []
        for c in d.get("cpv", []):
            for pref, nombre in self.cpv.items():
                if c.startswith(pref):
                    motivos.append(f"CPV {c} ({nombre})")
        txt = norm(" ".join(filter(None, [d.get("objeto"), d.get("titulo"), d.get("resumen"), " ".join(d.get("lotes") or [])])))
        kws = sorted({k for k, entera in self.kw if re.search(r"\b" + re.escape(k) + (r"\b" if entera else ""), txt)})
        if kws:
            motivos.append("palabras: " + ", ".join(kws[:6]))
        if not motivos:
            return None
        if not any(m.startswith("CPV") for m in motivos) and any(x in txt for x in self.excluir):
            return None
        return motivos

    def zona(self, d: dict):
        if any(n.startswith(self.nuts) for n in d.get("nuts", [])):
            return "lugar de ejecución (NUTS)"
        if (d.get("organo_cp") or "").startswith(self.cps) and not any(n.startswith("ES") and len(n) >= 5 for n in d.get("nuts", [])):
            return "sede del órgano"
        txt = norm(" ".join(filter(None, [d.get("objeto"), d.get("titulo"), d.get("resumen"), " ".join(d.get("lugar") or [])])))
        org = norm(" ".join(d.get("organos_jerarquia") or []) + " " + (d.get("organo_ciudad") or ""))
        for m in self.municipios:
            if re.search(r"\b" + re.escape(m) + r"\b", txt):
                return f"municipio citado ({m})"
        for o in self.organismos:
            if o in org or o in txt:
                # Organismo estatal/regional: solo si no hay NUTS de otra provincia
                otros = [n for n in d.get("nuts", []) if len(n) >= 5 and not n.startswith(self.nuts)]
                if not otros:
                    return f"organismo de la zona ({o})"
        if (d.get("organo_cp") or "").startswith(self.cps):
            return "sede del órgano (lugar fuera, revisar)"
        return None


# --------------------------------------------------------------------------- BOE (red de seguridad)

def items_boe(obj, seccion=None, depto=None, clave=None):
    """Recorre el JSON del sumario del BOE sin depender de su forma exacta (dict o lista)."""
    if isinstance(obj, dict):
        if clave == "seccion":
            seccion = obj.get("codigo", seccion)
        if clave == "departamento":
            depto = obj.get("nombre", depto)
        if "identificador" in obj and "titulo" in obj:
            yield seccion, depto, obj
        for k, v in obj.items():
            yield from items_boe(v, seccion, depto, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from items_boe(v, seccion, depto, clave)


def revisar_boe(cfg, filtro: Filtro, desde: dt.date, hasta: dt.date):
    res = []
    dia = desde
    while dia <= hasta:
        url = cfg["boe_api_sumario"].format(fecha=dia.strftime("%Y%m%d"))
        try:
            j = json.loads(descargar(url, intentos=2, aceptar="application/json"))
        except Exception as e:  # días sin BOE (domingos) devuelven 404
            if "404" not in str(e):
                print(f"  BOE {dia}: {e}", file=sys.stderr)
            dia += dt.timedelta(days=1)
            continue
        for seccion, depto, it in items_boe(j):
            if seccion and str(seccion).upper() != "5A":
                continue
            titulo = it.get("titulo", "")
            if not norm(titulo).startswith("anuncio de licitacion") and "licitacion" not in norm(titulo):
                continue
            d = {"id": it["identificador"], "titulo": titulo, "objeto": titulo, "organos_jerarquia": [depto or ""],
                 "organo": depto, "cpv": [], "nuts": [], "fuente": f"BOE {dia.isoformat()}",
                 "enlace": it.get("url_html") or f"https://www.boe.es/diario_boe/txt.php?id={it['identificador']}",
                 "actualizada": dia.isoformat()}
            s, z = filtro.sector(d), filtro.zona(d)
            if s and z:
                d["motivo_sector"], d["motivo_zona"] = s, z
                res.append(d)
        dia += dt.timedelta(days=1)
    return res


# --------------------------------------------------------------------------- pliegos

def bajar_pliegos(d: dict, max_mb: int) -> list[str]:
    carpeta = PLIEGOS / slug(d.get("expediente") or d["id"])
    carpeta.mkdir(parents=True, exist_ok=True)
    guardados = []
    for i, doc in enumerate(d.get("documentos", []), 1):
        base = slug(f"{doc['tipo']}-{doc['nombre']}")
        if not re.search(r"\.(pdf|docx?|xlsx?|zip|odt)$", base):
            base += ".pdf"
        destino = carpeta / base
        if destino.exists():
            guardados.append(str(destino.relative_to(RAIZ)))
            continue
        try:
            datos = descargar(doc["url"], intentos=2, timeout=120)
        except Exception as e:
            print(f"    pliego no descargado ({doc['nombre']}): {e}", file=sys.stderr)
            continue
        if len(datos) > max_mb * 1024 * 1024:
            print(f"    pliego demasiado grande, se omite: {doc['nombre']}", file=sys.stderr)
            continue
        destino.write_bytes(datos)
        guardados.append(str(destino.relative_to(RAIZ)))
    return guardados


# --------------------------------------------------------------------------- principal

def dias_habiles_hasta(fin: dt.datetime) -> int:
    dias, d = 0, AHORA.date()
    while d < fin.date():
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            dias += 1
    return dias


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", help="Fecha AAAA-MM-DD desde la que revisar (por defecto, la última ejecución)")
    ap.add_argument("--sin-pliegos", action="store_true")
    ap.add_argument("--sin-boe", action="store_true")
    ap.add_argument("--fichero-prueba", help="Leer un .atom local en vez de descargar (pruebas)")
    args = ap.parse_args()

    cfg = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
    filtro = Filtro(cfg)
    DATOS.mkdir(exist_ok=True)
    (DATOS / "novedades").mkdir(exist_ok=True)
    PLIEGOS.mkdir(exist_ok=True)

    f_estado = DATOS / "estado.json"
    estado = json.loads(f_estado.read_text()) if f_estado.exists() else {"vistas": {}}
    if args.desde:
        m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", args.desde)
        if not m:
            sys.exit(f"Fecha 'desde' no válida: {args.desde!r}. Usa el formato AAAA-MM-DD, por ejemplo 2026-11-13")
        desde = dt.datetime(int(m[1]), int(m[2]), int(m[3]), tzinfo=MADRID)
    elif estado.get("ultima_ejecucion"):
        desde = dt.datetime.fromisoformat(estado["ultima_ejecucion"]) - dt.timedelta(hours=cfg["margen_horas_solape"])
    else:
        desde = AHORA - dt.timedelta(days=cfg["dias_hacia_atras_primera_ejecucion"])
    print(f"Revisando publicaciones desde {desde:%Y-%m-%d %H:%M}", file=sys.stderr)

    f_abiertas, f_menores = DATOS / "abiertas.json", DATOS / "menores.json"
    abiertas = {d["id"]: d for d in json.loads(f_abiertas.read_text())} if f_abiertas.exists() else {}
    menores = {d["id"]: d for d in json.loads(f_menores.read_text())} if f_menores.exists() else {}
    novedades, errores = [], []

    fuentes_ok = 0
    inicio = time.time()
    limite_total = inicio + cfg.get("minutos_max_total", 140) * 60
    for fuente in cfg["fuentes_placsp"]:
        tipo = fuente.get("tipo", "licitacion")
        es_menor = tipo in ("menor", "consulta")
        desde_fuente, max_pag = desde, cfg["max_paginas_por_fuente"]
        if tipo == "menor":
            desde_fuente = max(desde, AHORA - dt.timedelta(days=cfg.get("dias_max_menores", 7)))
            max_pag = cfg.get("max_paginas_menores", max_pag)
        limite = min(limite_total, time.time() + cfg.get("minutos_max_por_fuente", 50) * 60)
        if time.time() > limite_total:
            errores.append(f"{fuente['nombre']}: no revisada (tiempo total agotado)")
            continue
        mejores, borradas = {}, {}
        errores_antes = len(errores)
        try:
            for d in entradas_fuente(fuente, desde_fuente, max_pag, args.fichero_prueba, limite):
                if d.get("borrada"):
                    borradas[d["id"]] = d.get("actualizada") or ""
                    continue
                s = filtro.sector(d)
                if not s:
                    continue
                z = filtro.zona(d)
                if not z:
                    continue
                d["motivo_sector"], d["motivo_zona"] = s, z
                if d["id"] not in mejores or (d.get("actualizada") or "") > (mejores[d["id"]].get("actualizada") or ""):
                    mejores[d["id"]] = d
        except TiempoAgotado as e:
            errores.append(f"{fuente['nombre']}: {e}")
        except Exception as e:
            errores.append(f"{fuente['nombre']}: {e}")
            print(f"ERROR en {fuente['nombre']}: {e}", file=sys.stderr)
        if len(errores) == errores_antes:
            fuentes_ok += 1
        for k, cuando in borradas.items():
            if k not in mejores or cuando >= (mejores[k].get("actualizada") or ""):
                mejores.pop(k, None)
                abiertas.pop(k, None)
        if True:
            for d in mejores.values():
                d["contrato_menor"] = tipo == "menor"
                d["consulta_preliminar"] = tipo == "consulta"
                previa = estado["vistas"].get(d["id"])
                d["novedad"] = "nueva" if previa is None else ("modificada" if previa != d.get("actualizada") else None)
                estado["vistas"][d["id"]] = d.get("actualizada")
                abierta = False
                if es_menor:
                    menores[d["id"]] = d
                else:
                    fin = parse_fecha(d.get("fin_plazo"))
                    abierta = (d.get("estado") in cfg["estados_abiertos"]) and (fin is None or fin >= AHORA)
                    if abierta:
                        abiertas[d["id"]] = d
                    else:
                        abiertas.pop(d["id"], None)
                if d["novedad"] and (abierta or es_menor):
                    novedades.append(d)
        if args.fichero_prueba:
            break

    if not args.sin_boe and not args.fichero_prueba and time.time() < limite_total + 10 * 60:
        try:
            for d in revisar_boe(cfg, filtro, desde.date(), AHORA.date()):
                if d["id"] not in estado["vistas"]:
                    estado["vistas"][d["id"]] = d["actualizada"]
                    d["novedad"] = "nueva (BOE)"
                    novedades.append(d)
        except Exception as e:
            errores.append(f"BOE: {e}")

    # Limpieza: cerrar las que vencieron, menores > 60 días
    for k, d in list(abiertas.items()):
        fin = parse_fecha(d.get("fin_plazo"))
        if fin and fin < AHORA:
            abiertas.pop(k)
    limite_menores = AHORA - dt.timedelta(days=60)
    for k, d in list(menores.items()):
        act = parse_fecha(d.get("actualizada"))
        if act and act < limite_menores:
            menores.pop(k)

    # Pliegos de las abiertas
    if cfg.get("descargar_pliegos") and not args.sin_pliegos and not args.fichero_prueba:
        for d in abiertas.values():
            if d.get("documentos") and time.time() < limite_total + 25 * 60:
                d["pliegos_descargados"] = bajar_pliegos(d, cfg["max_mb_por_pliego"])
        vivos = {slug(d.get("expediente") or d["id"]) for d in abiertas.values()}
        corte = time.time() - cfg["borrar_pliegos_tras_dias_cerrada"] * 86400
        for carpeta in PLIEGOS.iterdir():
            if carpeta.is_dir() and carpeta.name not in vivos and carpeta.stat().st_mtime < corte:
                shutil.rmtree(carpeta)

    for d in abiertas.values():
        fin = parse_fecha(d.get("fin_plazo"))
        d["dias_habiles_restantes"] = dias_habiles_hasta(fin) if fin else None

    orden = lambda d: d.get("fin_plazo") or "9999"
    f_abiertas.write_text(json.dumps(sorted(abiertas.values(), key=orden), ensure_ascii=False, indent=1), encoding="utf-8")
    f_menores.write_text(json.dumps(sorted(menores.values(), key=lambda d: d.get("actualizada") or "", reverse=True), ensure_ascii=False, indent=1), encoding="utf-8")
    hoy = AHORA.strftime("%Y-%m-%d")
    (DATOS / "novedades" / f"{hoy}.json").write_text(json.dumps(novedades, ensure_ascii=False, indent=1), encoding="utf-8")

    hist = DATOS / "historial.csv"
    nuevo = not hist.exists()
    with hist.open("a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if nuevo:
            w.writerow(["fecha_rastreo", "novedad", "expediente", "organo", "objeto", "presupuesto_sin_iva", "fin_plazo", "enlace"])
        for d in novedades:
            w.writerow([hoy, d.get("novedad"), d.get("expediente"), d.get("organo"), d.get("objeto") or d.get("titulo"),
                        d.get("presupuesto_sin_iva"), d.get("fin_plazo"), d.get("enlace")])

    escribir_resumen(abiertas, menores, novedades, errores, desde)
    if fuentes_ok or args.fichero_prueba:
        estado["ultima_ejecucion"] = AHORA.isoformat()
    else:
        print("Ninguna fuente de la Plataforma se pudo leer: la próxima ejecución volverá a revisar el mismo periodo", file=sys.stderr)
    estado["errores_ultima_ejecucion"] = errores
    f_estado.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")
    print(f"Hecho: {len(novedades)} novedades, {len(abiertas)} abiertas, {len(errores)} errores", file=sys.stderr)
    return 0


def eur(x):
    return f"{x:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".") if isinstance(x, (int, float)) else "—"


def escribir_resumen(abiertas, menores, novedades, errores, desde):
    l = [f"# Rastreo de licitaciones Navaxis — {AHORA:%d/%m/%Y %H:%M}", "",
         f"Revisado desde {desde:%d/%m/%Y %H:%M}. Novedades: **{len(novedades)}**. Abiertas del sector en zona: **{len(abiertas)}**.", ""]
    if errores:
        l += ["## ⚠ Fuentes con error", ""] + [f"- {e}" for e in errores] + [""]
    l += ["## Novedades", ""]
    if not novedades:
        l.append("Sin novedades.")
    for d in novedades:
        l.append(f"- **{d.get('objeto') or d.get('titulo')}** — {d.get('organo') or ''} — "
                 f"{eur(d.get('presupuesto_sin_iva'))} sin IVA — fin {d.get('fin_plazo') or '—'} — "
                 f"{d.get('novedad')}{' — CONTRATO MENOR' if d.get('contrato_menor') else ''}{' — CONSULTA PRELIMINAR' if d.get('consulta_preliminar') else ''} — [anuncio]({d.get('enlace')})")
        l.append(f"  - Expediente {d.get('expediente') or '—'} · {'; '.join(d.get('motivo_sector') or [])} · zona: {d.get('motivo_zona')}")
    l += ["", "## Todas las abiertas (por fin de plazo)", "", "| Fin de plazo | Días háb. | Objeto | Órgano | Sin IVA | Expediente |", "| --- | --- | --- | --- | --- | --- |"]
    for d in sorted(abiertas.values(), key=lambda d: d.get("fin_plazo") or "9999"):
        obj = (d.get("objeto") or d.get("titulo") or "").replace("|", "/")[:120]
        l.append(f"| {d.get('fin_plazo') or '—'} | {d.get('dias_habiles_restantes') if d.get('dias_habiles_restantes') is not None else '—'} | [{obj}]({d.get('enlace')}) | {(d.get('organo') or '').replace('|', '/')} | {eur(d.get('presupuesto_sin_iva'))} | {d.get('expediente') or '—'} |")
    if menores:
        l += ["", "## Contratos menores y consultas preliminares del sector (últimos 60 días)", ""]
        for d in list(menores.values())[:40]:
            l.append(f"- {'[CONSULTA] ' if d.get('consulta_preliminar') else '[MENOR] '}{d.get('objeto') or d.get('titulo')} — {d.get('organo')} — {eur(d.get('presupuesto_sin_iva'))} — [ficha]({d.get('enlace')})")
    (RAIZ / "NOVEDADES.md").write_text("\n".join(l) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
