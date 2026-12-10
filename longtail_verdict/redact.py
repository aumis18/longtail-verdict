"""Mask offensive token names. Mint addresses stay intact.

Bidi and other format controls are removed so a name cannot draw itself backwards.

Matching is on a normalized form: lowercase, leetspeak folded, letters only.
A slur glued into a symbol still matches. The stem list is stored as SHA-256
hashes of those normalized tokens, not as the words themselves. Raw strings
belong only in raw/*.json.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

# (sha256 of the normalized stem, length). Length >= 5 may match inside a
# longer token. Shorter stems match only when they are most of the token.
_STEMS = (
    ("120f6e5b4ea32f65bda68452fcfaaef06b0136e1d0e4a6f60bc3771fa0936dd6", 6),
    ("08a841e996781e9e77d30a4e4420a8f501a280b00624e6d1224bf54aaff73eba", 5),
    ("ae0d9bb54ee0354ad907196673312379d0d83cb45d0399056aa5a4b9e2e0cfec", 5),
    ("185e40a6e501023761eabba32424b60ee24131331ee4e6d863f36767a9b12e4c", 6),
    ("1290d04b901d01be931cf9d6dc72938028c730f3f74e12629d7735f4fdfed660", 6),
    ("f9d0d9b18ae9033a5ea36df19bf279b059e887a9ae785db81117bceaecc95933", 5),
    ("c3de533e9b7fe63b79f648687a30d2861edd92fe7c3cd1f2c485e0a605367624", 4),
    ("98b52c4b6b7d1f48e7477a5ccc10955dd195d0ac5a38c8281bfeb08762634909", 4),
    ("cc02032349c833ac5e97bac094560ed40e09acf34cb1978ab7a9840b9bf15b4d", 4),
    ("e7b98c6aa5b944e0b315d350d423f895ac9e44fb84f1534b18c2572370a67b9e", 4),
    ("8f5083e3e5c7dc8932f2bf58212f963f3a44752618c96297f82623f736c52738", 6),
    ("63bd9333b1a0b11da8d0b206c4b86cd2a5be63fb5e7b59cc5ac7131f3a257489", 5),
    ("9915ba2d822280f22c283df4e76584a40e0119fc58f73c5f84d4fdb04d04fa6f", 3),
    ("158869a97379229b7681efae9d7f9c9214134e836d649ba53477c0c111414d59", 6),
    ("16ea09fc78ca83ca502cbcf2377acdf280bf18f61e259153f0868405eedab5ef", 6),
    ("eef3bd091670c3447022d619c06ad15de96da72b5a66f28bb8b75d1b1c12a05f", 7),
    ("12e6274e4309293e2d480272b49a6c7c73a6a6b22678ba226b533c67006c17d1", 6),
    ("333f7618092958c75b8c5af6f1ec77b42803922a0fc6ff1570a8af3a3ab3b4a", 9),
    ("22fc75e65a0e9d34324092a7c6a8dba961853294abca4e5914e60c550f48e0c2", 7),
    ("3b1e0d7c5dd45583867e897943e37a940a7e7321022317dd3deea01963ee365e", 4),
    ("be00f1af522eaa99d3dc57b0e27162a5e8963e0e0e8b6cc5734f53d8e64ba2dc", 6),
    ("6d1833779e389477ac6757e19c371df8e141bd67bc83e4b596dfc8a1947db29d", 7),
    ("9d57436661e1dce7d4506378319b1d62c6677bae3794b9cb048cbb5a9844d478", 10),
    ("469c0fdb6020d4bffe12ec93e76150a08ef02e116fc856a84b24eb02a1d1a155", 5),
    ("886d51e97ad7931d0d2af8439ca6d9e4887e3c2b469ed247cbd68ceb3649ccde", 4),
    ("9ae315a94e428a7ee3b5e48adae6541965d93b86acf10ffa1c45b93b6fe577b4", 5),
    ("c2c3b68b48832afd9a4dbdd474c1b6c81c8baecdb71446f9947dac72dd0fe93d", 4),
    ("6ac3c336e4094835293a3fed8a4b5fedde1b5e2626d9838fed50693bba00af0e", 4),
    ("bb61ef40814ce34c1edf0edb609854be9793198a8f60b67d9fb26643c32281d3", 6),
    ("31506a8448a761a448a08aa69d9116ea8a6cb1c6b3f4244b3043051f69c9cc3c", 7),
    ("85fc17f7069acd39a5c636cd0a6530651096128da447959f5e250824857dc559", 4),
    ("986c99004163a6c5155bbd2bfadc37bee9e279b73c669211f432910425b8e6dd", 6),
    ("d75a838dc758ba17f28bd8dbac605cb70c35465263d5733164521de2f7ef7926", 5),
    ("f50c51ed2315dcf3fa88181cf033f8029cac64f7dea4048327ca032ec102ea74", 7),
    ("566f532d486c947709d3d0e6b7575af8380248db66dada211d58eb00ad585297", 4),
    ("ad505b0be8a49b89273e307106fa42133cbd804456724c5e7635bd953215d92a", 4),
    ("796e43a5a8cdb73b92b5f59eb50610cea3efa8ce229cd7f0557983091b2b4552", 4),
    ("7bc671151cbfaee7f32cd56e86a87b0be30fde8dc72c7f236d3ab2ce42cddbd5", 4),
    ("e512a05583448f44790783f986b1f36925c8cfc42338ca0e1caa637755bd15ae", 7),
    ("8c5c04391361cbf4afd74c5ed8101ea4af881c4ee3b3df1d5b3716a19b1a834d", 4),
)
_LEET = str.maketrans(
    {
        "0": "o",
        "1": "i",
        "2": "z",
        "3": "e",
        "4": "a",
        "5": "s",
        "6": "g",
        "7": "t",
        "8": "b",
        "9": "g",
        "@": "a",
        "$": "s",
        "!": "i",
        "+": "t",
    }
)
def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def strip_format_controls(value: object) -> str:
    """Drop bidi overrides and other format or control characters."""
    if value is None:
        return ""
    kept = []
    for ch in str(value):
        if "\u202a" <= ch <= "\u202e" or "\u2066" <= ch <= "\u2069" or ch in "\u200e\u200f":
            continue
        category = unicodedata.category(ch)
        if category in {"Cf", "Cc"}:
            continue
        kept.append(ch)
    return "".join(kept).strip()


def normalize_letters(value: object) -> str:
    """Lowercase, fold leetspeak, keep letters, collapse long repeats."""
    text = str(value or "").lower().translate(_LEET)
    letters = re.sub(r"[^a-z]", "", text)
    return re.sub(r"(.)\1{2,}", r"\1\1", letters)


def is_offensive(value: object) -> bool:
    """True when the normalized text contains an offensive stem."""
    norm = normalize_letters(value)
    if not norm:
        return False
    for digest, length in _STEMS:
        if length > len(norm):
            continue
        for start in range(0, len(norm) - length + 1):
            if _digest(norm[start : start + length]) != digest:
                continue
            if length >= 5 or start == 0 or length / len(norm) >= 0.6:
                return True
    return False


def _mask_span(word: str) -> str:
    if len(word) <= 1:
        return "*"
    if len(word) == 2:
        return word[0] + "*"
    return word[0] + ("*" * (len(word) - 2)) + word[-1]


def mask_profanity(value: object) -> str:
    """Star the interior letters of an offensive token.

    Leetspeak and symbols without spaces are covered. A mint address is
    unchanged unless the whole address is itself an offensive word.
    """
    if value is None:
        return ""

    def repl(match: re.Match[str]) -> str:
        token = match.group(0)
        if is_offensive(token):
            return _mask_span(token)
        return token

    return re.sub(r"[A-Za-z0-9@!$+]+", repl, str(value))


def hidden_label(mint: object) -> str:
    prefix = str(mint)[:4] if mint else ""
    suffix = f" ({prefix}…)" if prefix else ""
    return f"[name hidden]{suffix}"


def public_name(value: object, mint: object, *, safe_names: bool) -> str:
    """Hide a flagged name, or star the offensive letters."""
    if not value:
        return ""
    if safe_names and (str(value) == "[name hidden]" or is_offensive(value)):
        return hidden_label(mint)
    return mask_profanity(value)


def scrub_tree(value: object, replacements: list[tuple[str, str]]) -> object:
    """Replace raw offensive names. Short strings replace only as a whole value."""
    if isinstance(value, str):
        text = value
        for raw, safe in replacements:
            if not raw:
                continue
            if len(raw) < 4:
                if text == raw:
                    return safe
                continue
            text = text.replace(raw, safe)
        return text
    if isinstance(value, list):
        return [scrub_tree(item, replacements) for item in value]
    if isinstance(value, dict):
        return {key: scrub_tree(item, replacements) for key, item in value.items()}
    return value
