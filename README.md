# TV whiteboard

A read-only board for a living room TV: the week's calendar, to-dos, a Shopify store's numbers and a card
per agent. Standard-library Python. It serves on 127.0.0.1; `tailscale serve` can put it on your tailnet.
`publish.py` can copy chosen panels to GitHub Pages.

This is one person's setup with names and paths replaced. To run it you need to:

- copy `config.example.json` to `config.json` and fill it in
- change the paths at the top of `server.py`, `publish.py` and the files in `launchd/`
- supply `public/office-model.js`, exporting `officeRuby(snapshot)` and `officeGrok(cards, notes)` from your
  own status source (not included)
- connect Google Calendar and Shopify to Claude Code, which `fetch.py` uses to read them

Tests: `python3.11 -B -m unittest test_board`.
