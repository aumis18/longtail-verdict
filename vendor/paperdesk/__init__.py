"""Watch-only paper-desk core. See PROVENANCE.md."""

from paperdesk.dossier import stamp, verify
from paperdesk.judge import decide
from paperdesk.risk import parse_largest_accounts, parse_mint_account, parse_rugcheck
from paperdesk.scout import hits_from_dexscreener, hits_from_geckoterminal

__all__ = [
    "decide",
    "hits_from_dexscreener",
    "hits_from_geckoterminal",
    "parse_largest_accounts",
    "parse_mint_account",
    "parse_rugcheck",
    "stamp",
    "verify",
]
