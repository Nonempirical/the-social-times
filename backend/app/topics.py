"""The "Most important to me" topics: what the AI looks for, and keywords for when there is no AI.

Keywords match from the start of a word, in English, Swedish and German.
"""
import re

TOPICS = {
    "life_events": ("a personal life event: birth, wedding, engagement, birthday, graduation, new job, moving, illness, death",
                    r"engaged|wedding|married|was born|newborn|our baby|pregnan|birthday|graduat|new job|moved to|new apartment|new house|"
                    r"anniversary|passed away|rip\b|funeral|retire|bröllop|förlov|födelsedag|fyller \d|examen|flyttat|bebis|"
                    r"hochzeit|verlobt|geheiratet|geburtstag|geboren|schwanger|abschluss|umzug|umgezogen|gestorben|verstorben"),
    "everyday": ("an ordinary moment with family or friends",
                 r"famil|friends\b|mum\b|mom\b|dad\b|grandma|grandpa|kids\b|my (?:son|daughter|sister|brother)|weekend|"
                 r"vänner|mamma|pappa|mormor|farmor|morfar|farfar|barnen|helgen|freunde|mama\b|papa\b|oma\b|opa\b|kinder\b|wochenende"),
    "holiday_updates": ("travel, a trip or a holiday, including seasonal celebrations",
                        r"holidays?\b|vacation|trip\b|travel|beach|ski(?:ing)?\b|christmas|easter|midsummer|new year|"
                        r"semester|resa\b|resor|jul(?:en|afton)?\b|påsk|midsommar|nyår|urlaub|reise|strand|weihnacht|ostern|silvester"),
    "news": ("news: politics, current events, or news about a town, neighbourhood, club or local community",
             r"news|breaking|president|election|government|minister|parliament|court|war\b|protest|politic|report(?:s|ed)\b|"
             r"neighbou?r|community|local\b|our town|city council|volunteer|"
             r"nyhet|regering|riksdag|krig\b|grannar|kommun|lokal|förening|stadsdel|"
             r"nachricht|regierung|bundestag|wahl(?:en)?\b|krieg|politik|nachbar|gemeinde|verein\b|stadtteil|ehrenamt"),
    "events": ("an announcement of something upcoming: an event, launch, release, tour or deadline",
               r"upcoming|join us|tickets|tour dates|on tour|coming soon|save the date|launch|premiere|out now|register|"
               r"biljetter|kommer snart|släpps|premiär|anmäl|tickets|demnächst|erscheint|veranstaltung|anmeld|termin\b"),
    "hobbies": ("a hobby, DIY or creative work: art, music, crafts, building or repairing things, books, photography, cooking, gardening",
                r"diy\b|do it yourself|renovat|woodwork|sewing|recipe|bak(?:ed|ing)\b|cook|painting|drawing|art\b|artist|music|album|song|concert|book|garden|craft|knit|photograph|"
                r"gör det själv|snickra|renover|sy(?:r|ning)?\b|recept|måla|konst\b|musik|låt\b|konsert|bok\b|böcker|trädgård|stick(?:a|ning)\b|foto|"
                r"heimwerk|selbstgemacht|renovier|nähen|rezept|gebacken|kochen|malen|kunst|lied\b|konzert|buch|bücher|garten|basteln|stricken"),
    "sports": ("sports or exercise",
               r"sports?\b|football|soccer|basketball|tennis|hockey|marathon|running\b|workout|gym\b|olympi|championship|world cup|"
               r"fotboll|träning|löpning|mästerskap|fußball|training|laufen\b|meisterschaft|turnier"),
    "tips": ("practical advice, a how-to, an explanation or a recommendation",
             r"tips?\b|how to|tutorial|guide\b|learn\b|here's why|did you know|steps\b|"
             r"så här|råd\b|guide\b|lär dig|visste du|tipps?\b|anleitung|so geht|wusstest du|schritt"),
}
_RE = {k: re.compile(r"(?<!\w)(?:" + words + ")") for k, (_, words) in TOPICS.items()}

SPONSORED = re.compile(r"#ad\b|#sponsored|#werbung|#anzeige|#reklam|#annons|paid partnership|sponsored by|discount code|promo code|"
                       r"use (?:my )?code|% off\b|(?<!\w)(?:anzeige|werbung|rabattcode|rabattkod|betalt samarbete|annons)\b")
SHARED = re.compile(r"(?<!\w)(?:#?memes?\b|repost|regram|via @)|#relatable")


# topics that were merged into another one: old labels in the database are read with these
MERGED = {"local": "news"}


def norm_topics(topics: list[str] | None) -> list[str]:
    """Stored topics, with merged ones renamed and unknown ones dropped."""
    out = []
    for t in topics or []:
        t = MERGED.get(t, t)
        if t in TOPICS and t not in out:
            out.append(t)
    return out


def topics_in(text: str) -> list[str]:
    text = text.lower()
    return [k for k, r in _RE.items() if r.search(text)]
