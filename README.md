# fxrednote

Fixes rednote (小红书 / xiaohongshu) link previews on Discord.

This is made for [Embed Fixer](https://ef.seria.moe)

## Usage

Replace the domain of a rednote link with `fxrednote.seria.moe`:

| Link | Example |
|---|---|
| Share link | `xhslink.com/o/UYLfsAOonh` |
| Note | `xiaohongshu.com/explore/{id}?xsec_token=...` |
| Note | `xiaohongshu.com/discovery/item/{id}?xsec_token=...` |

Note links need their `xsec_token`, because rednote won't show a note without it.

## Running

```bash
uv run uvicorn fxrednote.main:app --port 8000
```

```bash
docker build -t fxrednote .
docker run -p 8000:8000 fxrednote
```
