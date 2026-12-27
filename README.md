# Song identifier

Paste the link to a video and get the name of the song in it.

The app downloads the video's audio with [yt-dlp](https://github.com/yt-dlp/yt-dlp), cuts up to
three 12-second samples with ffmpeg, and looks them up with [AudD](https://audd.io).

You can also type words that you heard, with or without a link. The app searches YouTube Music for them, and for the video's
caption when the sound gives no confirmed match. It suggests a song only when most results agree.
Otherwise it lists ordinary YouTube results for your words. This search needs no key.

## Start it with Docker

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/).

1. Open Docker Desktop and wait until it is running.
2. In this folder, run:

   ```bash
   docker compose up -d
   ```

   The first time takes a few minutes, because it builds the app.
3. Open <http://127.0.0.1:8000>.

After that, the app starts whenever Docker does. To start Docker with your computer, open **Settings >
General** in Docker Desktop and turn on **Start Docker Desktop when you sign in**.

| To do this | Run |
| --- | --- |
| Stop the app. It stays stopped until you start it | `docker compose stop` |
| Start it again | `docker compose up -d` |
| Use a changed `.env` | `docker compose up -d --force-recreate` |
| Use changed code or a new yt-dlp | `docker compose up -d --build` |
| See what went wrong | `docker compose logs --tail 50` |
| Use another port, such as 8010 | `PORT=8010 docker compose up -d` |

## Start it without Docker

You need [uv](https://docs.astral.sh/uv/). For YouTube you also need
[Deno](https://deno.com) or [Node.js](https://nodejs.org). ffmpeg is included.

```bash
uv run uvicorn song_identifier.app:app
```

Then open <http://127.0.0.1:8000>.

## If YouTube links stop working

YouTube changes often, so the downloader, yt-dlp, probably needs an update:

```bash
uv lock --upgrade-package yt-dlp
docker compose up -d --build
```

Without Docker, run only the first command, then restart the app.

## Set your AudD token

Without a token the app uses AudD's public `test` token, which allows about 10 requests a day.
Each video uses 1 to 3 requests. To use your own token:

1. Get one at <https://dashboard.audd.io>.
2. Copy `.env.example` to `.env` and set `AUDD_API_TOKEN`.
3. Restart the app. With Docker, run `docker compose up -d --force-recreate`.

## Lyrics

"Get lyrics" finds the lyrics of the song in a linked video, from [LRCLIB](https://lrclib.net) or the
video's captions, and writes them in English letters too. The meaning in English is shown when the
video has English captions. Lyrics are copyrighted, so get permission before you show them publicly.

## Limits

- Videos must be public, on a site that yt-dlp supports, and up to 1 hour long. Some sites need a
  login, which the app does not support.
- Playlists and live streams are not supported.
- The sound match recognizes released recordings, not humming or live singing. For those, type words
  you heard, in any language. English letters work too: YouTube understands most languages typed by ear, and
  the app turns Thai sounds into Thai script itself.
- A match that neither the video's title nor a second sample supports is shown as a possible match,
  because AudD can return a remix or parody instead of the original.
- A song is found only if it plays during one of the samples. For most videos, these start at about
  a quarter, half and three quarters of the way through.
- The app has no accounts or rate limits. Anyone who can open it can use up your AudD requests, so
  add access control before you put it on the internet.

You are responsible for following the terms of the sites whose videos you use.

## Develop

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```
