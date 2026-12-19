# FFmpeg: comprobaciones obligatorias antes de distribuir

Los metadatos de FFmpeg incluidos en el paquete recibido son contradictorios: el archivo de aviso identifica una variante como LGPL, pero su configuración de compilación contiene `--enable-gpl` y habilita bibliotecas GPL como `libx264` y `libx265`. Por tanto, ese aviso no debe reutilizarse como prueba de que los binarios son LGPL.

Antes de distribuir FFmpeg junto con la aplicación:

1. Seleccionar una compilación concreta y conservar el archivo original descargado.
2. Verificar `ffmpeg -version` y `ffmpeg -buildconf` de los binarios exactos.
3. Determinar la licencia aplicable según la configuración y bibliotecas habilitadas.
4. Conservar el código fuente correspondiente, los avisos y los materiales exigidos por la licencia.
5. Completar `vendor/ffmpeg/NOTICE.txt` y `vendor/ffmpeg/SOURCE_URL.txt` con datos de esa compilación exacta.
6. No afirmar que es LGPL si la configuración activa componentes GPL o si la procedencia no está verificada.

Los binarios no se incluyen en este repositorio inicial. El script de compilación exige que se añadan posteriormente junto con sus materiales de procedencia.
