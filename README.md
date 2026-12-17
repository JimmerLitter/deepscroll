# Deepscroll

A scroll feed that makes you smarter. Each day it picks the best ~70 new papers and news items in frontier AI,
robotics, EE and chips, fusion, and comms. Each one is a single card with a hook, why it matters, and a figure.
Like a card and its rabbit holes slot in a couple of cards later: the fundamentals and classic work behind it, each
linked to Wikipedia or the original paper. When today's drop runs out, evergreen deep cuts keep going.

It runs on free tiers only:

- **GitHub Actions** runs the pipeline three times a day. It fetches the feeds, has a free LLM score and write the
  cards (Gemini first, Groq as the fallback), checks that every rabbit-hole link is real, and saves its state on
  the `data` branch.
- **GitHub Pages** serves the app: an installable web app that also works offline. Your likes, saves and taste
  never leave your phone.

## Set up (once)

1. Create a free Gemini API key in [Google AI Studio](https://aistudio.google.com/apikey) and a free Groq key at
   [console.groq.com](https://console.groq.com/keys). Neither needs a card.
2. Store them as repo secrets. Each command asks for the value; don't paste keys anywhere else.

   ```sh
   gh secret set GEMINI_API_KEY
   gh secret set GROQ_API_KEY
   ```

3. On your iPhone, open <https://jimmerlitter.github.io/deepscroll/> in Safari, then tap Share, then
   Add to Home Screen.

Then start the first drop by hand: `gh workflow run feed.yml` (or Actions > feed > Run workflow). After that it
runs at 03:30, 13:30 and 20:30 UTC. Settings in the app shows when the feed last updated and which sources failed.

Google may use free-tier Gemini prompts to improve its products. The pipeline only sends public paper abstracts and
news snippets.

## Add a topic

Add a block to `config/topics.toml` and push. The next run picks it up, and it gets its own slider in Settings.

```toml
[[topic]]
id = "quantum"
label = "Quantum"
color = "#f472b6"
interests = "Quantum error correction, superconducting and trapped-ion hardware, quantum sensing."
arxiv = ["quant-ph"]

[[topic.feed]]
label = "Quantum Insider"
url = "https://thequantuminsider.com/feed/"
```

Other knobs live next to it: `config/sources.toml` (general feeds), `config/profile.toml` (who you are and what to
skip), `config/llm.toml` (model order and rate limits) and `config/settings.toml` (cards per day, windows).

## Run it locally

No keys needed: `--fake-llm` stands in for the model and still fetches real feeds.

```sh
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt      # macOS/Linux: .venv/bin/pip
.venv/Scripts/python -m pipeline.main --mode full --fake-llm --state-dir .demo/state --out .demo/site
.venv/Scripts/python -m http.server 8000 --directory .demo/site
```

Open <http://localhost:8000>. Tests: `pytest -q` for the pipeline and `npm test` for the app logic.
`python tools/make_icons.py` redraws the icons.
