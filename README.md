# AInews 1.0

Telegram news monitoring and intelligent event tracking system.

## Requirements

- Python 3.11+
- Telegram API credentials
- Telegram bot token
- OpenRouter API key

## Installation

1. Create virtual environment:

   python -m venv .venv

2. Activate it:

   Linux/macOS:
   source .venv/bin/activate

   Windows PowerShell:
   .venv\Scripts\Activate.ps1

3. Install dependencies:

   pip install -r requirements.txt

4. Copy environment template:

   cp .env.example .env

5. Edit `.env` and fill in your credentials.

6. Configure channels in `config.json`.

## Security

Never share `.env`, Telegram session files, database files or logs containing private information.

## Initial mode

The default configuration uses DRY_RUN=true and AUTO_PUBLISH=false.
No automatic messages should be published until explicitly enabled.
