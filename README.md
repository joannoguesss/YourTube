# YourTube

Pega un enlace de YouTube y se abre al momento, en tu propia página. También puedes buscar.
No usa tu cuenta ni cookies, y no guarda los vídeos: solo pasan por la memoria mientras los ves.

## Arrancar

```bash
./yourtube
```

Se abre en <http://localhost:8710>. Para pararlo, pulsa `Ctrl+C` en la terminal.

## Si YouTube cambia algo y deja de funcionar

```bash
./yourtube update
```

Actualiza yt-dlp y comprueba que YouTube responde. Después, vuelve a arrancar YourTube.

## Verlo en el iPhone u otro dispositivo de casa

```bash
./yourtube lan
```

La primera vez te pide que elijas una contraseña. Luego muestra la dirección que tienes que abrir
en el otro dispositivo, que debe estar en la misma red wifi. Para cambiar la contraseña, usa
`./yourtube password` y vuelve a arrancar.

- La contraseña se guarda cifrada en `.local/`, solo para tu usuario y fuera de git.
- Viaja por tu wifi sin cifrar: no uses este modo en redes públicas ni repitas una contraseña importante.
- Solo responde a direcciones de tu red local. No abras el puerto en el router.

## Qué no hace

- No muestra tus recomendados, porque para eso haría falta tu cuenta.
- No reproduce directos, vídeos privados, de pago, con DRM o con restricción de edad.
- Como máximo, trae de YouTube dos vídeos a la vez y hasta 1080p.

## Cómo funciona

yt-dlp localiza el vídeo y YourTube va pidiendo solo los trozos que necesitas (H.264 y AAC, sin
convertir nada). Guarda los últimos en memoria, con un máximo de 192 MB. yt-dlp sí guarda en
`~/.cache/yt-dlp` unos datos técnicos pequeños, nunca vídeo.

Necesita macOS con `uv` y `deno` (`brew install uv deno`). Pruebas automáticas:
`.venv/bin/python -m unittest`.
