# Actualizador de YT Downloader 4.5.2

## Alcance

La aplicación comprueba las GitHub Releases públicas y permite descargar
una actualización estable después de verificar su manifiesto firmado.

El actualizador no incorpora credenciales personales ni tokens de GitHub.

## Descubrimiento de versiones

- Consulta la API pública de GitHub Releases.
- Utiliza el repositorio `Koberxx-x/YT-Downloader`.
- No requiere autenticación cuando el repositorio y sus Releases son públicos.
- Los errores de red o de consulta no deben bloquear el inicio normal de
  la aplicación.

## Verificación criptográfica

El flujo de actualización utiliza:

- Firma Ed25519 del manifiesto.
- Clave pública integrada en la aplicación.
- Validación del esquema y de la versión.
- Restricción de las URL a los hosts HTTPS permitidos.
- Comprobación de que los datos del manifiesto coinciden con la Release.
- Comprobación del nombre, URL y tamaño del instalador frente a sus assets.
- Verificación del tamaño y SHA-256 del archivo descargado.

La clave privada de firma debe permanecer fuera del repositorio y de la
distribución de la aplicación. Nunca debe incluirse en el instalador.

## Descarga y consentimiento

El instalador se descarga en:

`%LOCALAPPDATA%/YTDownloader/updates`

La descarga utiliza un archivo temporal `.part`. El archivo definitivo
solo se conserva después de verificar el tamaño y el SHA-256 esperados.

La interfaz solicita consentimiento antes de descargar y vuelve a
solicitarlo antes de abrir el instalador verificado.

Si falla cualquier comprobación, el instalador no debe ejecutarse.

## SSL y certificados

Las conexiones del flujo real del actualizador utilizan un contexto SSL
creado por `updater.github_client._create_ssl_context()`.

Este contexto conserva los certificados de confianza del sistema y añade
el almacén de autoridades públicas distribuido por `certifi`.

La dependencia `certifi` se incluye en los requisitos de compilación y
en los componentes empaquetados por PyInstaller.

La verificación TLS permanece activada. No se desactiva la validación de
certificados para resolver errores de conexión.

## Publicación de una Release

Una Release estable debe incluir los assets requeridos por el actualizador:

- `update-manifest.json`
- `update-manifest.json.sig`
- El instalador correspondiente a esa versión.

El manifiesto debe describir exactamente el instalador publicado, incluyendo
su versión, URL, nombre, tamaño y SHA-256.

La firma detached debe corresponder a los bytes exactos del manifiesto.

Las Releases públicas son necesarias para el descubrimiento anónimo.
No se debe incorporar un token personal al ejecutable.

## Pruebas y limitaciones

Las pruebas automatizadas pueden simular respuestas de GitHub y descargas.
Eso no sustituye la validación de una Release pública real ni las pruebas
del ejecutable empaquetado en Windows.

Antes de considerar terminada una publicación, prueba la actualización
desde una instalación anterior y verifica los assets publicados.
