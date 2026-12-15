"""Zero-dependency bilingual localization mirroring src/Strings.cs."""

from __future__ import annotations

import locale
import os
from enum import Enum
from typing import Optional, Tuple


class UiLanguage(Enum):
    ZH = "zh"
    EN = "en"


def system_default() -> UiLanguage:
    for env_key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(env_key, "").strip().lower()
        if val and val not in ("c", "posix", "c.utf-8", "c.utf8"):
            return UiLanguage.ZH if val.startswith("zh") else UiLanguage.EN
    try:
        loc = locale.getlocale()[0] or ""
        if loc.lower().startswith("zh"):
            return UiLanguage.ZH
    except Exception:
        pass
    return UiLanguage.EN


def try_parse(value: Optional[str]) -> Tuple[bool, UiLanguage]:
    if value is not None:
        normalized = value.strip().lower()
        if normalized in ("zh", "cn") or normalized.startswith(("zh-", "zh_")):
            return True, UiLanguage.ZH
        if normalized == "en" or normalized.startswith(("en-", "en_")):
            return True, UiLanguage.EN
    return False, system_default()


def format_lang(language: UiLanguage) -> str:
    return "zh" if language == UiLanguage.ZH else "en"


class Strings:
    current: UiLanguage = system_default()

    @classmethod
    def t(cls, zh: str, en: str) -> str:
        return zh if cls.current == UiLanguage.ZH else en

    @classmethod
    def default_button_label(cls) -> str:
        return cls.t("拔线", "Drop")
