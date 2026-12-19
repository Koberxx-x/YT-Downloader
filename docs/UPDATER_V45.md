# Actualizador de YT Downloader 4.5.0 — Fase 1

Esta fase implementa únicamente la detección de nuevas versiones estables mediante la API pública de GitHub Releases. No descarga ni instala actualizaciones todavía.

## Comportamiento
- Comprobación automática 1,8 segundos después de iniciar la interfaz.
- Comprobación manual desde Ajustes.
- Preferencia `auto_app_updates` persistida en `%LOCALAPPDATA%/YTDownloader/settings.json`.
- Consulta asíncrona con timeout de 12 segundos.
- No requiere token ni credenciales cuando el repositorio y la Release sean públicos.
- Los errores de red no bloquean el inicio ni las descargas.

## Publicación necesaria para probar la consulta real
El repositorio debe ser público y debe existir una GitHub Release estable cuyo tag sea superior a `v4.5.0`. Mientras el repositorio sea privado, la API anónima puede devolver HTTP 404; esto es esperado y no debe solucionarse incorporando un token al ejecutable.

## Seguridad / alcance pendiente
La detección de versiones no equivale a una actualización segura. Antes de descargar o ejecutar un instalador se implementarán y probarán manifiesto firmado, verificación Ed25519, SHA-256, validación de URL/host, tamaño máximo, firma Authenticode y consentimiento explícito.
