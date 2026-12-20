# Changelog

## 4.5.2 - 2026-12-20

- Corregido el manejo de certificados SSL en el flujo real del actualizador.
- Las conexiones del actualizador utilizan un contexto SSL que conserva las autoridades de confianza del sistema y añade el almacén de certificados de certifi.
- Añadido certifi a las dependencias de compilación y a los componentes incluidos por PyInstaller.
- Mantenidas las verificaciones de manifiesto firmado Ed25519, SHA-256, tamaño, URL y consentimiento antes de ejecutar el instalador.
- Actualizadas las pruebas automatizadas y la documentación del proceso de compilación y actualización.


## 4.5.0 - 2026-12-19
- Añadida comprobación de versiones de YT Downloader mediante GitHub Releases.
- Comprobación automática al iniciar, configurable desde Ajustes.
- Conservado el botón de comprobación manual.
- Esta fase solo detecta versiones; descarga, firma e instalación se implementarán posteriormente.

[4.4.4] - Base inicial del repositorio

- Base de aplicación de escritorio con CustomTkinter y yt-dlp.
- Cola persistente, ajustes locales, historial y diagnóstico.
- Integración opcional de cookies del navegador o archivo local `cookies.txt`.
- Preparación de compilación Windows con PyInstaller e Inno Setup.
- Recursos gráficos y branding incluidos.

> Esta entrada identifica la versión declarada por el código fuente recibido. No implica que se hayan repetido pruebas funcionales de descarga o instalación en Windows durante la preparación del repositorio.
