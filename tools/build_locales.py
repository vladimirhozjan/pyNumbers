"""Write how each language spells dates and numbers to ``core/data/locales.json``.

A formula that joins a date or a number to a text spells it in the language of the document.
This script asks macOS for the forms and the Unicode CLDR for the words. It needs ``pip install babel``.
"""

import json
import subprocess
from pathlib import Path
from typing import Any

from babel import Locale

TARGET = Path(__file__).parents[1] / "src/pynumbers/core/data/locales.json"
SCRIPT = """
ObjC.import('Foundation');
function run() {
  const text = value => ObjC.deepUnwrap(value), found = {};
  const calendar = $.NSCalendar.calendarWithIdentifier('gregorian');
  const codes = ['USD', 'EUR', 'GBP', 'JPY', 'INR', 'KRW', 'CNY', 'BRL', 'CAD', 'AUD', 'NZD', 'MXN', 'HKD', 'TWD',
    'ILS', 'VND', 'PHP'];
  const symbol = (name, code) => {
    const money = $.NSNumberFormatter.alloc.init;
    money.locale = $.NSLocale.localeWithLocaleIdentifier(name);
    money.numberStyle = 2; money.currencyCode = code;
    return text(money.currencySymbol);
  };
  const common = Object.fromEntries(codes.map(code => [code, symbol('en', code)]));
  for (const name of text($.NSLocale.availableLocaleIdentifiers)) {
    const date = $.NSDateFormatter.alloc.init, number = $.NSNumberFormatter.alloc.init;
    const money = $.NSNumberFormatter.alloc.init, share = $.NSNumberFormatter.alloc.init;
    const place = $.NSLocale.localeWithLocaleIdentifier(name);
    date.locale = number.locale = money.locale = share.locale = place;
    date.calendar = calendar;
    date.dateStyle = 2; date.timeStyle = 0;
    const day = text(date.dateFormat);
    date.dateStyle = 1;
    const short = text(date.dateFormat);
    date.dateStyle = 0; date.timeStyle = 1;
    number.numberStyle = 1; money.numberStyle = 2; share.numberStyle = 3;
    const ledger = $.NSNumberFormatter.alloc.init;
    ledger.locale = place; ledger.numberStyle = 10;
    const code = text(money.currencyCode) || 'USD', symbols = {};
    for (const other of [...codes, code]) {
      const own = symbol(name, other);
      if (own !== (common[other] || other)) symbols[other] = own;
    }
    found[name] = {
      moment: day + " " + text(date.dateFormat), short: short,
      months: [text(date.monthSymbols), text(date.standaloneMonthSymbols), text(date.shortMonthSymbols)],
      days: [text(date.standaloneWeekdaySymbols), text(date.shortWeekdaySymbols)],
      halves: [text(date.AMSymbol), text(date.PMSymbol)],
      marks: [text(number.decimalSeparator), text(number.groupingSeparator), text(number.minusSign),
        text(number.stringFromNumber(0)),
        text(share.percentSymbol)],
      money: [code, text(money.positiveFormat), text(money.maximumFractionDigits), text(money.minimumGroupingDigits),
        text(money.negativeFormat),
        text(ledger.negativeFormat)],
      share: text(share.positiveFormat), symbols: symbols,
    };
  }
  return JSON.stringify(found);
}
"""
UNITS = ("week", "day", "hour", "minute", "second", "millisecond")
# How a spreadsheet writes TRUE and FALSE. The other languages keep the English words.
ANSWERS = {
    "ca": ("CERT", "FALS"),
    "da": ("SAND", "FALSK"),
    "de": ("WAHR", "FALSCH"),
    "es": ("VERDADERO", "FALSO"),
    "fi": ("TOSI", "EPÄTOSI"),
    "fr": ("VRAI", "FAUX"),
    "hu": ("IGAZ", "HAMIS"),
    "it": ("VERO", "FALSO"),
    "nl": ("WAAR", "ONWAAR"),
    "no": ("SANN", "USANN"),
    "pl": ("PRAWDA", "FAŁSZ"),
    "pt": ("VERDADEIRO", "FALSO"),
    "ru": ("ИСТИНА", "ЛОЖЬ"),
    "sv": ("SANT", "FALSKT"),
    "tr": ("DOĞRU", "YANLIŞ"),
}
LANGUAGES = (
    "ar ca cs da de el en en_AU en_GB es fi fr fr_CA he hi hr hu id it ja ko ms nl no pl "
    "pt_BR pt_PT ro ru sk sv th tr uk vi zh_CN zh_HK zh_TW"
)
# The form for "5 days", where the usual one is for fractions or begins with a preposition.
SEVERAL = {"pl": "many", "ru": "many", "uk": "many", "ro": "few", "ar": "few"}
LETTERS = {"ja": "short"}  # Its narrow form is English.
# Where the results of the app in tests/data/languages.json show another letter.
SEEN = {
    "de": {"minute": "m", "second": "s"},
    "pt_BR": {"day": "d", "minute": "m"},
    "sv": {"hour": "t"},
    "zh_CN": {"minute": "分"},
}


def words() -> dict[str, list]:
    """Return TRUE and FALSE and the units of durations, short and long, from the Unicode CLDR."""
    found = {}
    for name in LANGUAGES.split():
        language = name.split("_")[0]
        patterns = Locale.parse(name)._data["unit_patterns"]

        def unit(which: str, length: str, form: str, patterns: Any = patterns) -> str:
            forms = patterns[f"duration-{which}"][length]
            return forms.get(form, forms["other"]).replace("{0}", "").strip().rstrip(".")

        several = SEVERAL.get(language, "other")
        found[name] = [
            *ANSWERS.get(language, ("TRUE", "FALSE")),
            [SEEN.get(name, {}).get(which) or unit(which, LETTERS.get(language, "narrow"), "one") for which in UNITS],
            [unit(which, "long", "one") for which in UNITS],
            [unit(which, "long", several) for which in UNITS],
        ]
    return found


def main() -> None:
    made = subprocess.run(["osascript", "-l", "JavaScript", "-e", SCRIPT], capture_output=True, text=True, check=True)
    everything = json.loads(made.stdout)
    # A locale keeps only what it spells in another way than its language.
    kept = {}
    for name, facts in everything.items():
        parent = everything.get(name.split("_")[0]) if "_" in name else None
        own = facts if parent is None else {k: v for k, v in facts.items() if v != parent[k]}
        if own:
            kept[name] = own
    content = {"locales": kept, "words": words()}
    TARGET.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":"), sort_keys=True), "utf-8")
    print(len(kept), "locales,", TARGET.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
