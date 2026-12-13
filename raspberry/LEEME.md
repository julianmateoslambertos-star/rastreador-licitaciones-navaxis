# Rastreador de licitaciones en Raspberry Pi

La Plataforma de Contratación bloquea las conexiones que llegan desde GitHub, así que el rastreo diario se hace desde una Raspberry Pi conectada a Internet en la oficina o en casa (conexión normal en España).

## Qué comprar
- Raspberry Pi 4 (2 GB o más) o Raspberry Pi 5.
- Kit con fuente de alimentación oficial, caja y tarjeta microSD de 32 GB **con Raspberry Pi OS ya instalado** (así no hace falta grabarla desde un ordenador).
- Para la primera puesta en marcha: un monitor o televisor con HDMI (cable micro-HDMI en la Pi 4/5) y un teclado USB. Después ya no hacen falta.
- Mejor conectada al router con cable de red; también vale el wifi.

## Puesta en marcha (una sola vez)
1. Enchufa la Raspberry al monitor, al teclado, al router y a la corriente. Sigue el asistente de Raspberry Pi OS: idioma, wifi (si no usas cable), usuario y contraseña.
2. Crea en GitHub un permiso **solo para la Raspberry**: https://github.com/settings/personal-access-tokens/new
   - Token name: `raspberry-rastreador`
   - Expiration: la más larga que permita (anota la fecha para renovarlo).
   - Repository access: Only select repositories → `rastreador-licitaciones-navaxis`
   - Repository permissions: **Contents → Read and write**
3. En la Raspberry abre la **Terminal** y pega este comando:

   ```
   curl -fsSL https://raw.githubusercontent.com/julianmateoslambertos-star/rastreador-licitaciones-navaxis/main/raspberry/instalar.sh | bash
   ```

4. Cuando lo pida, pega el permiso de GitHub y pulsa Intro. El instalador deja programado el rastreo y lanza el primero (revisa los últimos 30 días).

## Qué hace cada día
- De lunes a viernes a las **6:20** descarga y filtra las licitaciones, baja los pliegos y sube los resultados a GitHub.
- A las **7:05** repite si el rastreo de las 6:20 falló.
- Cada 15 minutos mira si se ha pedido un rastreo desde GitHub (cambiando `.github/lanzar-rastreo.txt`); así Claude puede lanzarlo para pruebas.
- A las **7:37** la tarea programada de Claude lee los resultados y te manda el resumen.

## Si algo falla
- Registro: en la terminal de la Raspberry, `tail -50 ~/rastreador.log`
- Cambiar el permiso de GitHub (por caducidad): `rm ~/.config/rastreador-navaxis/token` y vuelve a pegar el comando de instalación.
- La Raspberry tiene que estar encendida y con Internet. Tras un corte de luz arranca sola y sigue funcionando.
