# YourTube

Paste a YouTube link and it opens right away, on your own page. You can also search.
It does not use your account or cookies, and it does not save videos: they only pass through
memory while you watch them.

## Start

```bash
./yourtube
```

It opens at <http://localhost:8710>. Press `Ctrl+C` in the terminal to stop it.

## If YouTube changes something and it stops working

```bash
./yourtube update
```

This updates yt-dlp and checks that YouTube responds. Then start YourTube again.

## Watch on your iPhone or another device at home

```bash
./yourtube lan
```

The first time, it asks you to choose a password. Then it shows the address to open on the other
device, which must be on the same Wi-Fi network. To change the password, run
`./yourtube password` and start YourTube again.

- Only a salted hash of the password is stored, in `.local/`, readable only by your user and kept out of git.
- The password travels over your Wi-Fi unencrypted: do not use this mode on public networks, and do not reuse an important password.
- It only answers addresses on your local network. Do not open the port on your router.

## What it does not do

- It does not show your recommendations, because that would need your account.
- It does not play live streams or private, paid, DRM-protected or age-restricted videos.
- It fetches at most two videos from YouTube at a time, up to 1080p.

## How it works

yt-dlp locates the video and YourTube requests only the pieces you need (H.264 and AAC, with no
conversion). It keeps the latest ones in memory, up to 192 MB. yt-dlp does store a little technical
data in `~/.cache/yt-dlp`, but never video.

It needs macOS with `uv` and `deno` (`brew install uv deno`). Run the automated tests with
`.venv/bin/python -m unittest`.
