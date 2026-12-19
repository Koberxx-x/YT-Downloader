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

## Fase de seguridad criptográfica (preparación)

- `updater/signature.py` firma y verifica los bytes exactos de un manifiesto con Ed25519.
- `updater/secure_manifest.py` verifica la firma, valida el esquema y restringe las URL a HTTPS de GitHub.
- El manifiesto declara el tamaño y SHA-256 del instalador; `verify_installer_file` comprueba ambos valores.
- La clave privada cifrada permanece fuera del repositorio. Solo la clave pública se distribuye con la aplicación.
- La integración de descarga/instalación todavía no está activada. La aplicación no debe descargar ni ejecutar instaladores basándose únicamente en el manifiesto hasta completar esa integración y sus pruebas.

### Esquema de manifiesto v1

```json
{
  "schema_version": 1,
  "app_id": "Koberxx-x/YT-Downloader",
  "version": "4.6.0",
  "channel": "stable",
  "release_url": "https://github.com/Koberxx-x/YT-Downloader/releases/tag/v4.6.0",
  "installer": {
    "name": "YTDownloader-Setup-4.6.0.exe",
    "url": "https://github.com/Koberxx-x/YT-Downloader/releases/download/v4.6.0/YTDownloader-Setup-4.6.0.exe",
    "size": 12345678,
    "sha256": "<64 caracteres hexadecimales>"
  }
}
```

La firma detached se publica como `manifest.json.sig` y contiene Base64 de la firma Ed25519 sobre los bytes exactos de `manifest.json`.

## Signed release integration (security update)

The application now uses `updater.release_updater` for the application update
flow. It discovers the latest public GitHub Release, downloads the exact
`update-manifest.json` and `update-manifest.json.sig` assets, verifies Ed25519,
and cross-checks the signed version and release URL against GitHub's release
metadata. The signed installer name, URL and size must also match an asset in
that same Release.

The installer is downloaded to `%LOCALAPPDATA%/YTDownloader/updates` using a
`.part` temporary file. The updater checks the signed byte size and SHA-256
before moving it to its final filename. The UI asks for confirmation before
downloading and asks again before opening the verified installer. Any
verification or download failure blocks execution.

Public GitHub Releases are required for anonymous discovery. A private
repository returns HTTP 404 to anonymous clients; no personal access token is
embedded in the application. Tests mock GitHub responses and downloads; a real
public Release and a Windows packaged build still need end-to-end validation.
