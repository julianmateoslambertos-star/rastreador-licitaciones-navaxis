# Rastreador de licitaciones en Windows

Mientras llega la Raspberry Pi, el rastreo diario se puede hacer desde un ordenador con Windows en España. Cuando la Raspberry esté instalada, hay que desactivar estas tareas para que no se dupliquen (ver abajo).

## Instalar (una sola vez, unos 5 minutos)
1. Crea en GitHub un permiso para este ordenador: https://github.com/settings/personal-access-tokens/new
   - Token name: `windows-rastreador` · Expiration: la más larga que permita
   - Only select repositories → `rastreador-licitaciones-navaxis`
   - Repository permissions: **Contents → Read and write**
2. Abre **PowerShell** (menú Inicio → escribe «PowerShell» → Intro; no hace falta como administrador).
3. Pega este comando y pulsa Intro:
   ```
   powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/julianmateoslambertos-star/rastreador-licitaciones-navaxis/main/windows/instalar.ps1 | iex"
   ```
4. Si falta Git o Python, el instalador los instala (Windows puede pedir permiso). Si te dice que cierres y vuelvas a abrir PowerShell, hazlo y pega otra vez el comando.
5. Cuando lo pida, pega el permiso de GitHub (no se ve al pegarlo) y pulsa Intro.

## Qué hace
- Lunes a viernes a las **6:20** (si el ordenador estaba apagado o dormido, en cuanto se enciende o se despierta), con repesca a las **7:05**.
- Cada 15 minutos mira si se ha pedido un rastreo desde GitHub.
- No abre ventanas: todo va en segundo plano.
- Registro: `%APPDATA%\rastreador-navaxis\rastreador.log`

## Ver o quitar las tareas
Menú Inicio → «Programador de tareas» → Biblioteca → tareas que empiezan por «Navaxis -». Para quitarlas al pasar a la Raspberry: clic derecho → Eliminar (o Deshabilitar).
