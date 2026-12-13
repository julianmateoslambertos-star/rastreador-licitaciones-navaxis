# Rastreador de licitaciones — Navaxis Sub S.L.

Cada día laborable, una **Raspberry Pi** de Navaxis ejecuta `rastreador.py` (la Plataforma de Contratación bloquea las conexiones desde GitHub; ver `raspberry/LEEME.md`). El programa:

1. Descarga los **datos abiertos oficiales** de la Plataforma de Contratación del Sector Público (ficheros ATOM de sindicación):
   - licitaciones publicadas en la Plataforma (Estado, CARM, ayuntamientos, Autoridades Portuarias, CSIC, Costas, CHS, Armada…);
   - plataformas autonómicas agregadas (Andalucía y otras);
   - contratos menores.
2. Revisa el **sumario del BOE** (sección V-A) como red de seguridad.
3. Filtra por **sector** (códigos CPV y palabras clave de `config.json`) y por **zona** (NUTS de Murcia, Alicante y Almería, códigos postales 30/03/04, municipios costeros y organismos que actúan en la zona).
4. **Descarga los pliegos** (PCAP, PPT y anexos) de cada licitación abierta en `pliegos/<expediente>/`.
5. Guarda los resultados en el repositorio:
   - `NOVEDADES.md` — resumen legible de la última ejecución;
   - `datos/abiertas.json` — todas las licitaciones del sector con plazo abierto;
   - `datos/novedades/AAAA-MM-DD.json` — lo nuevo o modificado cada día;
   - `datos/menores.json` — contratos menores del sector (últimos 60 días);
   - `datos/historial.csv` — registro de todo lo detectado.

Después, la tarea programada de Claude lee este repositorio y hace los estudios go/no-go con los pliegos ya descargados.

## Ajustar qué se vigila
Edita `config.json` (se puede hacer desde la web de GitHub, con el lápiz):
- `cpv_prefijos`: códigos CPV (basta el principio del código).
- `palabras_clave`: se buscan en el objeto, título y lotes, sin tildes ni mayúsculas.
- `zona`: provincias (NUTS), códigos postales, municipios y organismos.

El filtro está pensado para **pasarse de largo antes que quedarse corto**: es mejor descartar a mano alguna licitación que perderse una.

## Ejecutar a mano
Cambia el contenido de `.github/lanzar-rastreo.txt` (por ejemplo, con la fecha): la Raspberry lo detecta en menos de 15 minutos y lanza un rastreo.

## Qué no puede ver ningún rastreador
- Contratos menores adjudicados sin anuncio previo (se publican después).
- Procedimientos negociados sin publicidad (solo por invitación).
- Contrataciones de emergencia.
- Algún ayuntamiento que publique solo en un perfil propio fuera de la Plataforma: si se detecta alguno, se añade como fuente.
