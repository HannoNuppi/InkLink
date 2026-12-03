# InkLink

InkLink is a Windows-friendly PySide6 desktop client prototype with two main areas:

- **Custom Play** — create/join a small PC lobby using a shareable session code.
- **Lorebook** — browse online Splatoon lore collections, with image previews and links back to the original Inkipedia pages.

## Current scope

The Custom Play implementation currently provides a **lobby control channel**: it starts a TCP listener, generates a code containing the host's LAN address and access token, and lets other InkLink PCs join that lobby. It does **not** yet tunnel Splatoon game packets or modify/connect to a Switch game. A code containing a private LAN address only works when PCs share the same LAN or are connected through a suitable private network/VPN. Playing between separate home networks will need a relay/transport layer and game-protocol integration, which are deliberately not faked by this prototype.

The Lorebook fetches collection headings and image previews from Inkipedia at runtime. It does not bundle wiki images or reproduce full chat transcripts / log texts in the repository. Each entry links to its source page. Inkipedia pages may be incomplete or change their structure; unavailable images are shown as placeholders.

## Collections

- Splatoon, Splatoon 2 and Splatoon 3 Sunken Scroll indexes
- Splatoon Raiders Briny Scroll index
- Octo Expansion – Marina's chat sessions
- Splatoon 3 – Alterna Logs

The Raiders index is marked as under construction by Inkipedia, so its entries and previews can change.

## Run on Windows

1. Install Python 3.10 or newer.
2. Double-click `run_inklink.bat`, or run these commands:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   python main.py
   ```

The launcher creates a virtual environment and installs the listed dependencies on first start.

## Run the tests

```powershell
python -m unittest discover -s tests -v
```

## Notes

- The host and joining PCs must be able to reach each other on TCP port `47620` for the prototype lobby handshake.
- Treat session codes like temporary access credentials; share them only with people you trust.
- The current lobby is a prototype and has no end-to-end encryption.
- InkLink is an unofficial fan project and is not affiliated with Nintendo or Inkipedia. Splatoon names, game assets and associated rights belong to their respective owners. Images are loaded from Inkipedia's servers, subject to the source site's terms and rights.
