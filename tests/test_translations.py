"""Tests for Yahoo Finance translation files."""

import json
from pathlib import Path

TRANSLATIONS = (
    Path(__file__).parents[1]
    / "custom_components"
    / "yahoofinance"
    / "translations"
)


def _load(filename: str) -> dict:
    """Load a translation file."""
    return json.loads((TRANSLATIONS / filename).read_text(encoding="utf-8"))


def _flatten_keys(node: dict, prefix: str = "") -> set[str]:
    """Return every leaf and branch key in a nested translation dict."""
    keys: set[str] = set()
    for key, value in node.items():
        path = f"{prefix}.{key}" if prefix else key
        keys.add(path)
        if isinstance(value, dict):
            keys |= _flatten_keys(value, path)
    return keys


def test_simplified_chinese_translation_is_complete() -> None:
    """Chinese UI has every English key, with no empty translations."""
    english = _load("en.json")
    chinese = _load("zh-Hans.json")

    assert _flatten_keys(chinese) == _flatten_keys(english)

    def _assert_no_empty(node: dict) -> None:
        for value in node.values():
            if isinstance(value, dict):
                _assert_no_empty(value)
            else:
                assert isinstance(value, str) and value.strip()

    _assert_no_empty(chinese)


def test_chinese_labels_are_localized() -> None:
    """Key UI labels and placeholders are actually translated."""
    chinese = _load("zh-Hans.json")
    assert chinese["title"] == "雅虎财经"
    assert chinese["config"]["step"]["user"]["data"]["symbols"] == "股票代码"
    assert chinese["options"]["step"]["init"]["data"]["decimal_places"].startswith(
        "小数位数"
    )
    assert "{symbols}" in chinese["config"]["error"]["invalid_symbol"]
    assert (
        chinese["selector"]["scan_interval"]["options"]["manual"]
        == "手动（不轮询）"
    )
