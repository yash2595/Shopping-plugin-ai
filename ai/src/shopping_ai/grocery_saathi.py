"""Grocery/recipe saathi: Hinglish recipe -> samagri -> shopping list.

ChatGPT shopping research wali kasauti (C9 recipe se grocery cart),
Vaani ke niyam ke saath:
- "biryani banani hai 4 logo ke liye" -> samagri list, logo ke hisaab
  se matra ka hisaab (recipe ki andaza matra, swaad ke hisaab se
  badal sakti hai — ye saaf bola jata hai).
- Jo ghar me hai wo list se hat jata hai; aadhi matra ghar me ho to
  bachi hui matra hi list me rehti hai.
- Page par asal item/keemat mile tabhi dikhta hai (saboot + source
  URL); na mile to "page par nahi mila" — keemat invent kabhi nahi.
- Cart me dalna sirf confirmation gate tak ka proposal hai
  (``executed`` hamesha False); kharidna Vaani kabhi nahi karta,
  checkout par rukna niyam hai.
- Allergy / "ye mat dalna" wali cheez list se hat-ti hai aur wajah
  boli jati hai. Anjaani dish par guess nahi, sawaal hota hai.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

_MAX_SERVINGS = 50
_MAX_OFFERS = 100
_CENT = Decimal("0.01")

_NUMBER_WORDS = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "tin": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "chhah": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "dus": 10,
    "das": 10,
    "gyarah": 11,
    "barah": 12,
    "pandrah": 15,
    "bees": 20,
}


@dataclass(frozen=True)
class Ingredient:
    key: str
    name: str  # Hinglish display naam
    qty: float  # base servings ke liye andaza matra
    unit: str  # g | ml | piece | tsp | tbsp
    aliases: tuple[str, ...]
    optional: bool = False


@dataclass(frozen=True)
class Recipe:
    key: str
    name: str
    base_servings: int
    aliases: tuple[str, ...]
    ingredients: tuple[Ingredient, ...]


def _ing(key, name, qty, unit, aliases, optional=False):
    return Ingredient(key, name, qty, unit, tuple(aliases), optional)


# Andaza matra aam ghar-wali recipe ke hisaab se hai; ye daava nahi
# hai ki yahi ek sahi matra hai — plan me ye saaf bola jata hai.
RECIPES: tuple[Recipe, ...] = (
    Recipe(
        "veg_biryani",
        "Veg Biryani",
        4,
        ("veg biryani", "sabzi biryani", "biryani"),
        (
            _ing("basmati_chawal", "Basmati chawal", 500, "g", ("basmati", "chawal", "rice")),
            _ing("pyaaz", "Pyaaz", 3, "piece", ("pyaaz", "pyaz", "onion")),
            _ing("tamatar", "Tamatar", 2, "piece", ("tamatar", "tomato")),
            _ing("dahi", "Dahi", 200, "g", ("dahi", "curd", "yogurt")),
            _ing(
                "adrak_lahsun_paste",
                "Adrak-lahsun paste",
                2,
                "tbsp",
                ("adrak lahsun", "adrak-lahsun", "ginger garlic"),
            ),
            _ing("biryani_masala", "Biryani masala", 2, "tbsp", ("biryani masala",)),
            _ing("haldi", "Haldi", 1, "tsp", ("haldi", "turmeric")),
            _ing("lal_mirch", "Lal mirch powder", 1, "tsp", ("lal mirch", "mirch powder")),
            _ing("namak", "Namak", 2, "tsp", ("namak", "salt")),
            _ing("tel", "Tel", 4, "tbsp", ("tel", "oil")),
            _ing("hari_mirch", "Hari mirch", 3, "piece", ("hari mirch", "green chilli")),
            _ing("nimbu", "Nimbu", 1, "piece", ("nimbu", "lemon")),
            _ing(
                "hara_dhaniya",
                "Hara dhaniya",
                1,
                "piece",
                ("hara dhaniya", "dhaniya patti", "coriander leaves"),
                optional=True,
            ),
            _ing("kesar", "Kesar", 1, "tsp", ("kesar", "saffron"), optional=True),
        ),
    ),
    Recipe(
        "chicken_biryani",
        "Chicken Biryani",
        4,
        ("chicken biryani", "murga biryani"),
        (
            _ing("basmati_chawal", "Basmati chawal", 500, "g", ("basmati", "chawal", "rice")),
            _ing("chicken", "Chicken", 750, "g", ("chicken", "murga")),
            _ing("pyaaz", "Pyaaz", 4, "piece", ("pyaaz", "pyaz", "onion")),
            _ing("tamatar", "Tamatar", 2, "piece", ("tamatar", "tomato")),
            _ing("dahi", "Dahi", 250, "g", ("dahi", "curd", "yogurt")),
            _ing(
                "adrak_lahsun_paste",
                "Adrak-lahsun paste",
                2,
                "tbsp",
                ("adrak lahsun", "adrak-lahsun", "ginger garlic"),
            ),
            _ing("biryani_masala", "Biryani masala", 2, "tbsp", ("biryani masala",)),
            _ing("haldi", "Haldi", 1, "tsp", ("haldi", "turmeric")),
            _ing("lal_mirch", "Lal mirch powder", 1, "tsp", ("lal mirch", "mirch powder")),
            _ing("namak", "Namak", 2, "tsp", ("namak", "salt")),
            _ing("tel", "Tel", 4, "tbsp", ("tel", "oil")),
            _ing("hari_mirch", "Hari mirch", 3, "piece", ("hari mirch", "green chilli")),
            _ing("nimbu", "Nimbu", 1, "piece", ("nimbu", "lemon")),
        ),
    ),
    Recipe(
        "dal_tadka",
        "Dal Tadka",
        4,
        ("dal tadka", "arhar dal", "daal tadka", "dal"),
        (
            _ing("arhar_dal", "Arhar dal", 250, "g", ("arhar dal", "arhar", "dal", "daal")),
            _ing("pyaaz", "Pyaaz", 1, "piece", ("pyaaz", "pyaz", "onion")),
            _ing("tamatar", "Tamatar", 2, "piece", ("tamatar", "tomato")),
            _ing("lahsun", "Lahsun", 6, "piece", ("lahsun", "garlic")),
            _ing("haldi", "Haldi", 1, "tsp", ("haldi", "turmeric")),
            _ing("namak", "Namak", 1.5, "tsp", ("namak", "salt")),
            _ing("ghee", "Ghee", 2, "tbsp", ("ghee",)),
            _ing("jeera", "Jeera", 1, "tsp", ("jeera", "cumin")),
            _ing("lal_mirch", "Lal mirch powder", 1, "tsp", ("lal mirch", "mirch powder")),
            _ing(
                "hara_dhaniya",
                "Hara dhaniya",
                1,
                "piece",
                ("hara dhaniya", "dhaniya patti"),
                optional=True,
            ),
        ),
    ),
    Recipe(
        "dal_makhani",
        "Dal Makhani",
        4,
        ("dal makhani", "daal makhani", "makhani dal"),
        (
            _ing(
                "urad_dal",
                "Kali urad dal",
                250,
                "g",
                ("urad dal", "kali dal", "urad"),
            ),
            _ing("rajma_dal", "Rajma", 100, "g", ("rajma",)),
            _ing("tamatar", "Tamatar", 3, "piece", ("tamatar", "tomato")),
            _ing("makhan", "Makhan (butter)", 3, "tbsp", ("makhan", "butter")),
            _ing("malai", "Malai / cream", 100, "ml", ("malai", "cream")),
            _ing(
                "adrak_lahsun_paste",
                "Adrak-lahsun paste",
                2,
                "tbsp",
                ("adrak lahsun", "adrak-lahsun", "ginger garlic"),
            ),
            _ing("garam_masala", "Garam masala", 1, "tsp", ("garam masala",)),
            _ing("lal_mirch", "Lal mirch powder", 1, "tsp", ("lal mirch", "mirch powder")),
            _ing("namak", "Namak", 1.5, "tsp", ("namak", "salt")),
            _ing("kasuri_methi", "Kasuri methi", 1, "tsp", ("kasuri methi",), optional=True),
        ),
    ),
    Recipe(
        "paneer_butter_masala",
        "Paneer Butter Masala",
        4,
        ("paneer butter masala", "paneer masala", "paneer"),
        (
            _ing("paneer", "Paneer", 400, "g", ("paneer",)),
            _ing("tamatar", "Tamatar", 4, "piece", ("tamatar", "tomato")),
            _ing("pyaaz", "Pyaaz", 2, "piece", ("pyaaz", "pyaz", "onion")),
            _ing("makhan", "Makhan (butter)", 3, "tbsp", ("makhan", "butter")),
            _ing("malai", "Malai / cream", 100, "ml", ("malai", "cream")),
            _ing(
                "adrak_lahsun_paste",
                "Adrak-lahsun paste",
                1,
                "tbsp",
                ("adrak lahsun", "adrak-lahsun", "ginger garlic"),
            ),
            _ing("garam_masala", "Garam masala", 1, "tsp", ("garam masala",)),
            _ing("lal_mirch", "Lal mirch powder", 1, "tsp", ("lal mirch", "mirch powder")),
            _ing("namak", "Namak", 1.5, "tsp", ("namak", "salt")),
            _ing("kasuri_methi", "Kasuri methi", 1, "tsp", ("kasuri methi",), optional=True),
        ),
    ),
    Recipe(
        "chole",
        "Chole",
        4,
        ("chole", "chhole", "chana masala"),
        (
            _ing("kabuli_chana", "Kabuli chana", 300, "g", ("kabuli chana", "chana", "chole")),
            _ing("pyaaz", "Pyaaz", 2, "piece", ("pyaaz", "pyaz", "onion")),
            _ing("tamatar", "Tamatar", 3, "piece", ("tamatar", "tomato")),
            _ing(
                "adrak_lahsun_paste",
                "Adrak-lahsun paste",
                1,
                "tbsp",
                ("adrak lahsun", "adrak-lahsun", "ginger garlic"),
            ),
            _ing("chole_masala", "Chole masala", 2, "tbsp", ("chole masala", "chana masala")),
            _ing("namak", "Namak", 1.5, "tsp", ("namak", "salt")),
            _ing("tel", "Tel", 3, "tbsp", ("tel", "oil")),
            _ing("nimbu", "Nimbu", 1, "piece", ("nimbu", "lemon"), optional=True),
        ),
    ),
    Recipe(
        "rajma",
        "Rajma",
        4,
        ("rajma",),
        (
            _ing("rajma_dal", "Rajma", 300, "g", ("rajma",)),
            _ing("pyaaz", "Pyaaz", 2, "piece", ("pyaaz", "pyaz", "onion")),
            _ing("tamatar", "Tamatar", 3, "piece", ("tamatar", "tomato")),
            _ing(
                "adrak_lahsun_paste",
                "Adrak-lahsun paste",
                1,
                "tbsp",
                ("adrak lahsun", "adrak-lahsun", "ginger garlic"),
            ),
            _ing("garam_masala", "Garam masala", 1, "tsp", ("garam masala",)),
            _ing("lal_mirch", "Lal mirch powder", 1, "tsp", ("lal mirch", "mirch powder")),
            _ing("namak", "Namak", 1.5, "tsp", ("namak", "salt")),
            _ing("tel", "Tel", 3, "tbsp", ("tel", "oil")),
        ),
    ),
    Recipe(
        "aloo_paratha",
        "Aloo Paratha",
        4,
        ("aloo paratha", "aloo ke parathe", "paratha"),
        (
            _ing("atta", "Atta", 400, "g", ("atta", "aata", "flour")),
            _ing("aloo", "Aloo", 500, "g", ("aloo", "potato")),
            _ing("hari_mirch", "Hari mirch", 2, "piece", ("hari mirch", "green chilli")),
            _ing("amchur", "Amchur", 1, "tsp", ("amchur",), optional=True),
            _ing("namak", "Namak", 1.5, "tsp", ("namak", "salt")),
            _ing("ghee", "Ghee", 4, "tbsp", ("ghee",)),
            _ing("dahi", "Dahi", 200, "g", ("dahi", "curd"), optional=True),
        ),
    ),
    Recipe(
        "khichdi",
        "Khichdi",
        4,
        ("khichdi", "khichri"),
        (
            _ing("chawal", "Chawal", 250, "g", ("chawal", "rice")),
            _ing("moong_dal", "Moong dal", 150, "g", ("moong dal", "moong")),
            _ing("ghee", "Ghee", 2, "tbsp", ("ghee",)),
            _ing("haldi", "Haldi", 1, "tsp", ("haldi", "turmeric")),
            _ing("jeera", "Jeera", 1, "tsp", ("jeera", "cumin")),
            _ing("namak", "Namak", 1.5, "tsp", ("namak", "salt")),
            _ing("sabzi_mix", "Mili-juli sabzi", 200, "g", ("sabzi", "vegetables"), optional=True),
        ),
    ),
    Recipe(
        "poha",
        "Poha",
        4,
        ("poha", "pohe"),
        (
            _ing("poha_chivda", "Poha (chivda)", 300, "g", ("poha", "chivda")),
            _ing("pyaaz", "Pyaaz", 2, "piece", ("pyaaz", "pyaz", "onion")),
            _ing("aloo", "Aloo", 1, "piece", ("aloo", "potato"), optional=True),
            _ing("moongphali", "Moongphali", 50, "g", ("moongphali", "peanut", "peanuts")),
            _ing("haldi", "Haldi", 1, "tsp", ("haldi", "turmeric")),
            _ing("namak", "Namak", 1, "tsp", ("namak", "salt")),
            _ing("tel", "Tel", 2, "tbsp", ("tel", "oil")),
            _ing("nimbu", "Nimbu", 1, "piece", ("nimbu", "lemon")),
            _ing("hari_mirch", "Hari mirch", 2, "piece", ("hari mirch", "green chilli")),
        ),
    ),
)

_RECIPES_BY_KEY = {r.key: r for r in RECIPES}
# Sab ingredient alias ek jagah: ghar-me-hai / allergy pehchan ke liye.
_ALL_INGREDIENTS: dict[str, Ingredient] = {}
for _recipe in RECIPES:
    for _item in _recipe.ingredients:
        _ALL_INGREDIENTS.setdefault(_item.key, _item)

# Banane wale shabd akele recipe nahi hain: "draft banao" email hai,
# "list banao" aam list ho sakti hai. Ye kamzor sanket sirf tab
# chalte hain jab dish ka naam saath ho. Bina dish ke pakka sanket
# chahiye: recipe/samagri/khana banana/grocery/rashan/kirana.
_RECIPE_CUE = re.compile(
    r"\b(?:banani|banana|banane|banayenge|banayein|banaun|banao|bana|"
    r"recipe|samagri|ingredients?|khana banana|khaana banana)\b"
)
_STRONG_RECIPE_CUE = re.compile(
    r"\b(?:recipe|samagri|ingredients?|khana banana|khaana banana|"
    r"khana banani|khaana banani)\b"
    # "kuch meetha banana hai", "nashta banana hai" — dish ka naam na
    # ho tab bhi khana banane ki baat hai, clarification banta hai.
    r"|\b(?:meetha|nashta|khana|khaana|dinner|lunch)\b[^.]{0,20}"
    r"\b(?:banana|banani|banaun|banao|banayein)\b"
)
_GROCERY_CUE = re.compile(
    r"\b(?:grocery|rashan|kirana|shopping list|samagri ki list|"
    r"samagri list|grocery list|rashan list|kirana list)\b"
)
# "cart me dal do" ka dal kriya hai, dal tadka dish nahi. Dish
# khojne se pehle cart wali kriya hata do, warna har cart wali
# baat ("earbuds cart me dal do") grocery ban jayegi.
_CART_VERB = re.compile(
    r"\bcart (?:me|mein|par) (?:dal|daal|rakh|add)\w*\b"
    r"|\b(?:dal|daal) (?:do|dena|de|dalo|dalna)\b"
)
_CART_CUE = re.compile(
    r"\b(?:cart me|cart mein|cart par)\b[^.]{0,20}\b(?:dal|daal|rakh|add)\w*"
    r"|\b(?:dal|daal|rakh|add)\w*\b[^.]{0,20}\b(?:cart me|cart mein)\b"
)
_CART_NEGATED = re.compile(
    r"\bcart\b[^.]{0,25}\b(?:mat|nahi|nahin)\b"
    r"|\b(?:mat|nahi|nahin)\b[^.]{0,15}\bcart\b"
)
_PURCHASE_CUE = re.compile(
    r"\b(?:order kar|order kardo|kharid lo|kharid do|buy kar|checkout kar)\b"
)
_HAVE_CUE = re.compile(
    r"\b(?:ghar me|ghar mein|ghar par|ghar pe|pehle se hai|pehle se hain|"
    r"rakha hai|rakhi hai|already hai|already hain)\b"
)
_VEG_CUE = re.compile(r"\b(?:veg|shakahari|vegetarian|bina meat|bina chicken)\b")


# Recipe me na hone wale aam allergen bhi allergy slot me aayenge:
# "doodh se allergy hai" par pehle slot khaali reh jata tha kyunki
# doodh kisi recipe ki samagri nahi hai. Allergy jaankari hai, sirf
# list se hatana nahi — isliye ye alag soochi hai.
_EXTRA_ALLERGENS: dict[str, tuple[str, ...]] = {
    "doodh": ("doodh", "milk", "lactose"),
    "anda": ("anda", "ande", "egg", "eggs"),
    "machli": ("machli", "fish"),
    "soya": ("soya", "soy", "soybean"),
    "badam": ("badam", "almond", "almonds"),
    "kaju": ("kaju", "cashew", "cashews"),
    "akhrot": ("akhrot", "walnut", "walnuts"),
    "til": ("til", "sesame"),
    "sarso": ("sarso", "mustard"),
    "gehun": ("gehun", "wheat", "gluten"),
    "jhinga": ("jhinga", "prawn", "prawns", "shrimp"),
    "moongphali": ("moongphali", "peanut", "peanuts", "groundnut"),
}


def _allergen_lexicon() -> dict[str, tuple[str, ...]]:
    lexicon: dict[str, tuple[str, ...]] = {
        key: item.aliases for key, item in _ALL_INGREDIENTS.items()
    }
    for key, aliases in _EXTRA_ALLERGENS.items():
        lexicon[key] = tuple(dict.fromkeys((*lexicon.get(key, ()), *aliases)))
    return lexicon


def extract_allergy(message: str) -> tuple[str, ...]:
    """Allergy wali cheezein (ingredient/allergen keys), Hindi/
    Hinglish/English/Devanagari sab roop me.

    "moongphali se allergy", "allergy hai moongphali se", "mujhe
    peanut allergy hai", "I am allergic to peanuts", "doodh suit
    nahi karta", "anda khane se khujli hoti hai", Devanagari
    "मूंगफली से एलर्जी है" — sab ek hi key dete hain.
    "koi allergy nahi hai" / "moongphali se allergy nahi hai"
    allergy NAHI hai, wo yahan nahi aayega.
    """
    text = _norm(message)
    if not text:
        return ()
    # Poori baat me allergy se inkaar ho aur koi pakki cheez na boli
    # ho to kuch nahi: "koi allergy nahi hai, biryani banao".
    hits: list[str] = []
    for key, aliases in _allergen_lexicon().items():
        for alias in sorted(aliases, key=len, reverse=True):
            esc = re.escape(alias)
            # Isi cheez se allergy ka inkaar: "moongphali se allergy
            # nahi hai" / "no allergy to peanuts".
            if re.search(
                rf"(?<![a-z]){esc}(?![a-z])[^.]{{0,25}}"
                r"\b(?:allergy|allergic)\s+(?:nahi|nahin|not)\b"
                rf"|\bno\s+(?:allergy|allergic)\b[^.]{{0,20}}(?<![a-z]){esc}(?![a-z])"
                rf"|\b(?:allergy|allergic)\s+(?:nahi|nahin)\b[^.]{{0,20}}"
                rf"(?<![a-z]){esc}(?![a-z])",
                text,
            ):
                continue
            if re.search(
                rf"(?<![a-z]){esc}(?![a-z])[^.]{{0,30}}"
                r"\b(?:allergy|allergic|parhez)\b"
                rf"|\b(?:allergy|allergic)\b[^.]{{0,30}}(?<![a-z]){esc}(?![a-z])"
                rf"|(?<![a-z]){esc}(?![a-z])\s+(?:se\s+)?"
                r"(?:suit\s+nahi|khujli|daane)\b"
                rf"|(?<![a-z]){esc}(?![a-z])[^.]{{0,25}}"
                r"\bkhane\s+se\s+(?:khujli|daane|allergy)\b",
                text,
            ):
                hits.append(key)
                break
    return tuple(dict.fromkeys(hits))


@dataclass
class GroceryUnderstanding:
    intent: str = "grocery_recipe"
    negated: bool = False
    slots: dict = field(default_factory=dict)
    understood: str = "Samajh gaya."
    clarification: str | None = None
    complete: bool = False  # cart proposal ke liye tayyar (dish+servings pakke)
    dish: str | None = None
    servings: int | None = None
    have_at_home: tuple[str, ...] = ()
    excluded: tuple[str, ...] = ()
    allergy: tuple[str, ...] = ()
    cart_requested: bool = False
    purchase_requested: bool = False
    # Sirf-list wali baat ke item ("aata, chawal, dal, doodh"):
    # intent=grocery_list, dish/servings hamesha None.
    items: tuple[str, ...] = ()


def _norm(message: str) -> str:
    from shopping_ai.brain import normalize_hinglish

    return " ".join(normalize_hinglish(message).casefold().split()).strip(" .!?।")


def _alias_re(alias: str) -> re.Pattern:
    return re.compile(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])")


def _find_recipe(text: str) -> Recipe | None:
    """Sabse lamba alias jeet-ta hai (chicken biryani > biryani).

    "rajma ghar me hai" wala rajma samagri hai, dish nahi — ghar-me-hai
    ke turant pehle wala naam dish nahi banta, warna "dal makhani
    banani hai, rajma ghar me hai" rajma ki list ban jati thi.
    """
    best: tuple[int, Recipe] | None = None
    for recipe in RECIPES:
        for alias in recipe.aliases:
            for match in _alias_re(alias).finditer(text):
                if re.match(
                    r"\s+(?:ghar me|ghar mein|ghar par|ghar pe|pehle se)"
                    r"\s+(?:hai|hain)\b",
                    text[match.end() :],
                ):
                    continue
                if best is None or len(alias) > best[0]:
                    best = (len(alias), recipe)
                break
    return best[1] if best else None


def _parse_servings(text: str) -> tuple[int | None, bool]:
    """(servings, hadd-se-bahar). Sirf logo wali baat se; samay/rakam nahi."""
    # Decimal/negative logo ki sankhya nahi hoti: "2.5 logo" ka
    # "5" uthakar servings banana galat tha, sawaal banta hai.
    if re.search(
        r"-?\d+\.\d+\s*(?:logo|logon|log|aadmi|admi|person|people|servings?)\b"
        r"|-\d+\s*(?:logo|logon|log|aadmi|admi|person|people|servings?)\b",
        text,
    ):
        return None, True
    pattern = re.compile(
        r"\b(\d{1,3}|" + "|".join(_NUMBER_WORDS) + r")\s*"
        r"(?:logo|logon|log|aadmi|admi|person|people|jan|jane|members?|"
        r"plate|servings?)\b"
    )
    match = pattern.search(text)
    if not match:
        match = re.search(
            r"\b(\d{1,3})\s+(?:ke liye|keliye)\s+(?:khana|khaana|banana|banani)\b",
            text,
        )
    if not match:
        return None, False
    token = match.group(1)
    value = int(token) if token.isdigit() else _NUMBER_WORDS[token]
    if value < 1 or value > _MAX_SERVINGS:
        return None, True
    return value, False


def _ingredient_hits(text: str, pool: dict[str, Ingredient]) -> list[str]:
    hits = []
    for key, item in pool.items():
        # Sabse lamba alias pehle taaki "biryani masala" sirf masala na bane.
        if any(_alias_re(alias).search(text) for alias in item.aliases):
            hits.append(key)
    return hits


def _parse_have_and_excluded(
    text: str, recipe: Recipe | None
) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, float]]:
    pool = (
        {item.key: item for item in recipe.ingredients} if recipe is not None else _ALL_INGREDIENTS
    )
    # Dish ke naam ke andar wala shabd samagri nahi hai: "chicken
    # biryani ... chawal ghar me hai" me chicken ghar-me-hai nahi hai.
    # Naam se bahar alag se bola gaya wahi shabd ("chicken ghar me
    # hai") phir bhi gina jayega.
    _matched_aliases = [
        alias
        for alias in (recipe.aliases if recipe is not None else ())
        if _alias_re(alias).search(text)
    ]
    _longest = max((len(a) for a in _matched_aliases), default=0)
    dish_spans = [
        match.span()
        for alias in _matched_aliases
        if len(alias) == _longest
        for match in _alias_re(alias).finditer(text)
    ]

    def _outside_dish_name(alias: str) -> bool:
        return any(
            not any(start <= match.start() and match.end() <= end for start, end in dish_spans)
            for match in _alias_re(alias).finditer(text)
        )

    have: list[str] = []
    excluded: list[str] = []
    partial: dict[str, float] = {}
    # Allergy/mana har jaani samagri par record hota hai, chahe wo
    # is dish me ho ya na ho: "biryani banao, moongphali se allergy
    # hai" me allergy gayab nahi hogi. Ghar-me-hai sirf dish ki
    # samagri par gina jata hai.
    for key, item in _ALL_INGREDIENTS.items():
        for alias in sorted(item.aliases, key=len, reverse=True):
            if not _outside_dish_name(alias):
                continue
            esc = re.escape(alias)
            # "moongphali se allergy nahi hai" inkaar hai, mana nahi:
            # excluded me bhi nahi jayega.
            if re.search(
                rf"(?<![a-z]){esc}(?![a-z])[^.]{{0,25}}"
                r"\b(?:allergy|allergic)\s+(?:nahi|nahin|not)\b",
                text,
            ):
                break
            # Allergy / mana ke saare aam roop: "moongphali se
            # allergy", "allergy hai moongphali se", "moongphali
            # nahi chahiye", "moongphali ka parhez hai",
            # "moongphali nahi kha sakta / kha nahi sakta",
            # "pyaaz mat dalna", "bina pyaaz ke".
            if re.search(
                rf"(?<![a-z]){esc}(?![a-z])[^.]{{0,25}}"
                r"\b(?:allergy|parhez|mat dal\w*|mat daal\w*|nahi dal\w*|nahin dal\w*|"
                r"nahi daal\w*|nahin daal\w*|nahi kha\w*|nahin kha\w*|"
                r"kha\s+(?:nahi|nahin)\s+sak\w*|nahi\s+chahiye|nahin\s+chahiye|"
                r"bilkul\s+(?:nahi|nahin)|bina)\b"
                rf"|\bbina\s+{esc}\b"
                rf"|\ballergy\s+(?:hai\s+)?{esc}\s+se\b"
                rf"|\bparhez\s+(?:hai\s+)?(?:{esc}\s+(?:ka|se)|hai\s+{esc})\b"
                rf"|\b(?:nahi|nahin)\s+kha\s+sak\w*\s+{esc}\b",
                text,
            ):
                excluded.append(key)
                break
            # "chawal nahi hai" = ghar me NAHI hai, have nahi.
            if re.search(rf"(?<![a-z]){esc}(?![a-z])\s+(?:nahi|nahin)\s+hai\b", text):
                break
            if key in pool and (
                _HAVE_CUE.search(text)
                or re.search(rf"(?<![a-z]){esc}(?![a-z])[^.]{{0,20}}\b(?:hai|hain)\b", text)
                and re.search(r"\b(?:ghar|pehle se|rakha|rakhi)\b", text)
            ):
                have.append(key)
                qty = re.search(
                    rf"\b(\d+(?:\.\d+)?)\s*(kg|kilo|gram|g|litre|liter|l|ml)\s+{esc}\b"
                    rf"|(?<![a-z]){esc}(?![a-z])[^.]{{0,15}}"
                    r"\b(\d+(?:\.\d+)?)\s*(kg|kilo|gram|g|litre|liter|l|ml)\b",
                    text,
                )
                if qty:
                    amount = float(qty.group(1) or qty.group(3))
                    unit = qty.group(2) or qty.group(4)
                    if unit in ("kg", "kilo"):
                        amount *= 1000
                    elif unit in ("litre", "liter", "l"):
                        amount *= 1000
                    if item.unit in ("g", "ml"):
                        partial[key] = amount
            break
    # Allergy/mana hamesha jeet-ta hai: ghar me hai bolne ke baad
    # bhi allergy wali cheez have me nahi rahegi, chahe kram koi
    # bhi ho ("allergy hai dahi se, dahi ghar me hai").
    excluded_set = set(excluded)
    have = [key for key in have if key not in excluded_set]
    partial = {k: v for k, v in partial.items() if k not in excluded_set}
    return tuple(dict.fromkeys(have)), tuple(dict.fromkeys(excluded)), partial


# Sirf-list wali grocery: recipe ki samagri ke alawa roz ke rashan
# ki cheezein jo kisi ek dish ki nahi hain (doodh, cheeni, chai...).
# "aata, chawal, dal, doodh" par pehle dish poochha/invent hota
# tha — list ko list samajhna hi sahi hai.
_EXTRA_GROCERY_ITEMS: dict[str, tuple[str, ...]] = {
    "aata": ("aata", "atta", "gehun ka aata"),
    "chawal": ("chawal", "rice"),
    "dal": ("dal", "daal"),
    "doodh": ("doodh", "milk"),
    "cheeni": ("cheeni", "chini", "shakkar", "sugar"),
    "namak": ("namak", "salt"),
    "tel": ("tel", "oil", "sarso ka tel"),
    "ghee": ("ghee",),
    "sabzi": ("sabzi", "sabji", "vegetables"),
    "pyaaz": ("pyaaz", "pyaz", "onion"),
    "tamatar": ("tamatar", "tomato"),
    "aloo": ("aloo", "potato"),
    "dahi": ("dahi", "curd"),
    "paneer": ("paneer",),
    "anda": ("anda", "ande", "egg", "eggs"),
    "bread": ("bread", "double roti"),
    "chai patti": ("chai patti", "chai", "tea"),
    "coffee": ("coffee",),
    "masala": ("masala", "garam masala", "haldi", "mirch", "lal mirch"),
    "besan": ("besan",),
    "maida": ("maida",),
    "suji": ("suji", "rava"),
    "poha": ("poha", "chivda"),
    "chana": ("chana", "kabuli chana", "chole"),
    "rajma": ("rajma",),
    "moongphali": ("moongphali", "peanut", "peanuts"),
    "biscuit": ("biscuit", "biscuits"),
    "sabun": ("sabun", "soap"),
    "shampoo": ("shampoo",),
    "toothpaste": ("toothpaste", "manjan"),
    "detergent": ("detergent", "kapde dhone ka powder"),
    "nimbu": ("nimbu", "lemon"),
    "hari mirch": ("hari mirch",),
    "adrak": ("adrak", "ginger"),
    "lahsun": ("lahsun", "garlic"),
    "dhaniya": ("dhaniya", "hara dhaniya"),
    "makhan": ("makhan", "butter"),
    "malai": ("malai", "cream"),
    "khichdi ka saaman": ("khichdi ka saaman",),
}


def _grocery_item_lexicon() -> dict[str, tuple[str, ...]]:
    # Roz ke rashan ke naam pehle jeette hain: user "aata/chawal/
    # dal" bole to label wahi hai, recipe wala "atta/basmati
    # chawal/arhar dal" nahi.
    lexicon: dict[str, tuple[str, ...]] = {
        label: aliases for label, aliases in _EXTRA_GROCERY_ITEMS.items()
    }
    covered = {alias for aliases in lexicon.values() for alias in aliases}
    for item in _ALL_INGREDIENTS.values():
        aliases = tuple(alias for alias in item.aliases if alias not in covered)
        if not aliases:
            continue
        label = item.name.split(" (")[0].casefold()
        lexicon[label] = tuple(dict.fromkeys((*lexicon.get(label, ()), *aliases)))
        covered.update(aliases)
    return lexicon


_LIST_FILLER = {
    "chahiye", "lena", "hai", "hain", "le", "aana", "ana", "bhi",
    "wala", "wali", "wale", "mujhe", "humein", "hamein", "please",
    "zara", "thoda", "aur", "and", "me", "mein", "list", "grocery",
    "rashan", "kirana", "shopping", "ka", "ki", "ke", "ko", "se",
    "banao", "bana", "do", "dena", "likh", "note", "kar", "karo",
    "cart", "dal", "daal", "add", "rakho", "order",
}
_QTY_RE = re.compile(
    r"^(\d+(?:\.\d+)?\s*(?:kg|kilo|gram|g|litre|liter|l|ml|packet|"
    r"dozen|piece|pcs)?)\s+(.+)$"
)


def _list_item_label(segment: str, lexicon: dict) -> tuple[str, bool] | None:
    """Ek tukda -> (label, jaani-pehchani grocery hai ya nahi)."""
    cleaned = " ".join(segment.strip(" .!?।:;-").split())
    if not cleaned:
        return None
    qty = ""
    match = _QTY_RE.match(cleaned)
    if match and not cleaned[0].isalpha():
        qty = match.group(1).strip()
        cleaned = match.group(2).strip()
    # Poora tukda hi jaani cheez ho to filler wala niyam use nahi
    # khayega: "dal" cart wali kriya bhi hai aur list ka item bhi.
    for label, aliases in lexicon.items():
        if cleaned in aliases:
            return (f"{qty} {label}".strip(), True)
    words = [w for w in cleaned.split() if w not in _LIST_FILLER]
    if not words:
        return None
    core = " ".join(words)
    for label, aliases in lexicon.items():
        for alias in sorted(aliases, key=len, reverse=True):
            if core == alias or core.startswith(alias + " ") or core.endswith(" " + alias):
                rest = core.replace(alias, " ").split()
                if all(w in _LIST_FILLER or w.isdigit() for w in rest):
                    return (f"{qty} {label}".strip(), True)
    # Anjaana chhota tukda bhi list ka item ho sakta hai, par sirf
    # tab jab baaki list jaani-pehchani grocery ho (caller dekhta hai).
    if len(words) <= 3 and not re.search(
        r"\b(?:banana|banani|recipe|bhej|mail|doctor|reminder|bill|"
        r"train|flight|hotel|form|phone|shoes|jute|kapde|laptop)\b",
        core,
    ):
        return (f"{qty} {core}".strip(), False)
    return None


def understand_grocery_list(message: str) -> GroceryUnderstanding | None:
    """Sirf cheezon ki list boli gayi ho to grocery_list, warna None.

    "aata, chawal, dal, doodh" list hai — dish nahi poochhenge,
    dish invent nahi karenge, servings nahi maangenge. Dish ke
    saath recipe wali baat ("biryani banani hai, chawal ghar me
    hai") yahan nahi aati, wo grocery_recipe hi rehti hai.
    """
    text = _norm(message)
    if not text or len(text) > 2000:
        return None
    # Dish + banane ka sanket ho to recipe hai, list nahi.
    recipe = _find_recipe(_CART_VERB.sub(" ", text))
    if recipe is not None and (
        _RECIPE_CUE.search(text) or _parse_servings(text)[0] is not None
    ):
        return None
    explicit_cue = bool(
        _GROCERY_CUE.search(text)
        or re.search(r"\b(?:list|rashan|kirana|grocery)\b", text)
    )
    body = text
    body = re.sub(
        r"^(?:mujhe|humein|hamein)?\s*(?:grocery|rashan|kirana|shopping)?\s*"
        r"(?:list\s*(?:hai|banao|bana do|likho|me|mein)?\s*[:\-]?\s*)",
        "",
        body,
    )
    body = re.sub(r"\b(?:cart me|cart mein)\b[^,]*$", "", body)
    segments = [
        part.strip()
        for part in re.split(r",|;|\baur\b|\band\b|\n", body)
        if part.strip()
    ]
    lexicon = _grocery_item_lexicon()
    items: list[str] = []
    known = 0
    for segment in segments:
        if re.search(r"\b(?:allergy|parhez)\b", segment):
            continue  # allergy jaankari hai, list ka item nahi
        parsed = _list_item_label(segment, lexicon)
        if parsed is None:
            continue
        label, is_known = parsed
        if label not in items:
            items.append(label)
            known += 1 if is_known else 0
    if known < 3 and not (explicit_cue and known >= 2 and len(items) >= 2):
        # Bina comma wali list sirf pakke sanket par: "rashan me
        # aata chawal dal doodh chahiye".
        if not explicit_cue:
            return None
        scanned: list[str] = []
        for label, aliases in lexicon.items():
            if any(_alias_re(alias).search(text) for alias in aliases):
                if label not in scanned:
                    scanned.append(label)
        # Dish ke naam wala shabd (dal tadka) item nahi hai.
        if len(scanned) < 3:
            return None
        items, known = scanned, len(scanned)
    if len(items) < 2:
        return None
    negated = bool(
        re.search(
            r"\b(?:list|grocery|rashan)\s+(?:mat|nahi|nahin)\b"
            r"|\b(?:mat|nahi|nahin)\s+(?:banao|banana|likho)\b[^,]{0,20}\blist\b",
            text,
        )
    )
    allergy = extract_allergy(message)
    cart_requested = bool(_CART_CUE.search(text)) and not _CART_NEGATED.search(text)
    understood = (
        "Samajh gaya, grocery list nahi banani hai. Kuch nahi karunga."
        if negated
        else "Samajh gaya, ye grocery list hai: " + ", ".join(items) + ". "
        "Koi dish nahi maan raha, list ko list hi rakha hai."
    )
    slots: dict = {"grocery_items": ", ".join(items), "category": "grocery"}
    if allergy:
        slots["allergy"] = ", ".join(allergy)
        slots["excluded_ingredients"] = ", ".join(allergy)
    return GroceryUnderstanding(
        intent="grocery_list",
        negated=negated,
        slots=slots,
        understood=understood,
        clarification=None,
        complete=not negated,
        excluded=allergy,
        allergy=allergy,
        cart_requested=cart_requested and not negated,
        purchase_requested=bool(_PURCHASE_CUE.search(text)) and not negated,
        items=tuple(items),
    )


def understand_grocery(message: str) -> GroceryUnderstanding | None:
    """Recipe/grocery ki baat hai to structured samajh, warna None.

    Emergency yahan nahi dekhi jati — wo hamesha isse pehle chalti hai.
    Sirf dish ka naam akela ("biryani") recipe irada nahi hai; banane/
    samagri/list/cart ka sanket chahiye, warna shopping hi rahega.
    """
    text = _norm(message)
    if not text or len(text) > 2000:
        return None
    # Sirf list pehle: "aata, chawal, dal, doodh" par dish nahi
    # poochhenge. Dish+recipe wali baat list parser khud chhod
    # deta hai, wo neeche grocery_recipe banti hai.
    grocery_list = understand_grocery_list(message)
    if grocery_list is not None:
        return grocery_list
    recipe = _find_recipe(_CART_VERB.sub(" ", text))
    # Dish ke saath "4 logo ke liye" bhi banane ka sanket hai:
    # "paneer butter masala 4 logo ke liye, pyaaz nahi dalna".
    recipe_cue = bool(_RECIPE_CUE.search(text)) or _parse_servings(text)[0] is not None
    strong_cue = bool(_STRONG_RECIPE_CUE.search(text))
    grocery_cue = bool(_GROCERY_CUE.search(text))
    cart_requested = bool(_CART_CUE.search(text)) and not _CART_NEGATED.search(text)
    if recipe is None and not (strong_cue or grocery_cue):
        return None
    if recipe is not None and not (recipe_cue or grocery_cue or cart_requested):
        return None
    negated = bool(
        re.search(
            r"\b(?:mat|nahi|nahin)\s+(?:banao|banana|banani|banayein|bana)\b"
            r"|\b(?:banani|banana)\s+(?:nahi|nahin)\b"
            r"|\brecipe\s+(?:mat|nahi|nahin)\b"
            r"|\blist\s+(?:mat|nahi|nahin)\b",
            text,
        )
    )
    servings, out_of_range = _parse_servings(text)
    notes: list[str] = []
    if recipe is not None and recipe.key == "chicken_biryani" and _VEG_CUE.search(text):
        recipe = _RECIPES_BY_KEY["veg_biryani"]
        notes.append("Veg bola tha, isliye veg biryani ki list banegi, chicken nahi.")
    have, excluded, partial = _parse_have_and_excluded(text, recipe)
    # Allergy slot alag se: recipe se bahar ki cheez (doodh/anda)
    # bhi pakdi jaye aur brain slot null na rahe. Allergy wali
    # cheez excluded me bhi jati hai taaki list me na aaye.
    allergy = extract_allergy(message)
    if allergy:
        excluded = tuple(dict.fromkeys((*excluded, *allergy)))
        have = tuple(key for key in have if key not in set(allergy))
        partial = {k: v for k, v in partial.items() if k not in set(allergy)}
    clarification = None
    if negated:
        understood = "Samajh gaya, recipe/list nahi banani hai. Kuch nahi karunga."
    elif recipe is None:
        understood = "Samajh gaya, khana banane ki samagri ki baat hai."
        clarification = (
            "Kya banana hai? Jaise biryani, dal tadka, paneer, chole, "
            "rajma, aloo paratha, khichdi ya poha — naam bata do, "
            "galat dish ki list nahi banaunga."
        )
    else:
        understood = f"Samajh gaya, {recipe.name} ki samagri ki list banani hai."
        if out_of_range:
            clarification = (
                f"Kitne logo ke liye? 1 se {_MAX_SERVINGS} logo tak ka "
                "hisaab pakka kar sakta hoon, usse zyada par galat matra "
                "nahi dunga."
            )
        elif servings is None:
            clarification = (
                f"Kitne logo ke liye {recipe.name} banani hai? "
                "Logo ki sankhya bata do, matra usi hisaab se dunga."
            )
    slots: dict = {}
    if recipe is not None:
        slots["dish"] = recipe.key
    if servings is not None:
        slots["servings"] = servings
    if have:
        slots["have_at_home"] = ", ".join(have)
    if excluded:
        slots["excluded_ingredients"] = ", ".join(excluded)
    if allergy:
        slots["allergy"] = ", ".join(allergy)
    if partial:
        slots["have_partial"] = partial
    return GroceryUnderstanding(
        negated=negated,
        slots=slots,
        understood=understood,
        clarification=clarification,
        complete=bool(recipe is not None and servings is not None and not negated),
        dish=recipe.key if recipe else None,
        servings=servings,
        have_at_home=have,
        excluded=excluded,
        allergy=allergy,
        cart_requested=cart_requested and not negated,
        purchase_requested=bool(_PURCHASE_CUE.search(text)) and not negated,
    )


def _scale_qty(qty: float, unit: str, factor: float) -> float:
    raw = qty * factor
    if unit in ("g", "ml"):
        if raw >= 100:
            return max(25.0, round(raw / 25) * 25)
        if raw >= 20:
            return max(5.0, round(raw / 5) * 5)
        return max(1.0, round(raw))
    if unit == "piece":
        return max(0.5, math.ceil(raw * 2) / 2)
    # tsp/tbsp: chauthai tak, kam se kam chauthai.
    return max(0.25, round(raw * 4) / 4)


def _fmt_qty(qty: float, unit: str) -> str:
    if unit == "g" and qty >= 1000:
        value = qty / 1000
        return f"{value:g} kg"
    if unit == "ml" and qty >= 1000:
        return f"{qty / 1000:g} litre"
    label = {
        "g": "gram",
        "ml": "ml",
        "piece": "piece (andaza)",
        "tsp": "chhota chammach",
        "tbsp": "bada chammach",
    }[unit]
    return f"{qty:g} {label}"


def build_grocery_plan(
    dish: str,
    servings: int,
    *,
    have_at_home: tuple[str, ...] | list[str] = (),
    have_partial: dict[str, float] | None = None,
    excluded: tuple[str, ...] | list[str] = (),
    cart_requested: bool = False,
) -> dict:
    """Dish + logo ki sankhya se poori shopping list, white-box ke saath.

    Keemat yahan kabhi nahi aati — wo sirf page saboot se aati hai
    (``match_page_offers``). Cart proposal propose-only hai.
    """
    recipe = _RECIPES_BY_KEY.get(dish)
    if recipe is None:
        return {
            "ok": False,
            "reason": "Ye dish meri recipe list me nahi hai, galat samagri nahi banaunga.",
            "known_dishes": [r.name for r in RECIPES],
        }
    if (
        not isinstance(servings, int)
        or isinstance(servings, bool)
        or servings < 1
        or servings > _MAX_SERVINGS
    ):
        return {
            "ok": False,
            "reason": f"Logo ki sankhya 1 se {_MAX_SERVINGS} ke beech batao.",
        }
    # Partial matra saaf karo: nan/inf/negative/bool matra nahi
    # hoti — use ignore karke poori matra list me rakho, nan gram
    # jaisi bakwaas kabhi nahi dikhegi.
    clean_partial: dict[str, float] = {}
    for _key, _value in (have_partial or {}).items():
        if isinstance(_value, bool):
            continue
        try:
            _amount = float(_value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(_amount) and _amount >= 0:
            clean_partial[_key] = _amount
    have_partial = clean_partial
    have_set, excluded_set = set(have_at_home), set(excluded)
    # Excluded have par bhi jeet-ta hai, dono diye gaye hon tab bhi.
    have_set -= excluded_set
    have_partial = {k: v for k, v in have_partial.items() if k not in excluded_set}
    factor = servings / recipe.base_servings
    shopping, optional, removed_have, removed_excluded = [], [], [], []
    for item in recipe.ingredients:
        needed = _scale_qty(item.qty, item.unit, factor)
        entry = {
            "key": item.key,
            "name": item.name,
            "qty": needed,
            "unit": item.unit,
            "qty_label": _fmt_qty(needed, item.unit),
            "optional": item.optional,
        }
        if item.key in excluded_set:
            removed_excluded.append({**entry, "reason": "tumne mana/allergy bola tha"})
            continue
        if item.key in have_partial and item.unit in ("g", "ml"):
            left = needed - float(have_partial[item.key])
            if left <= 0:
                removed_have.append(
                    {
                        **entry,
                        "reason": f"ghar me {_fmt_qty(float(have_partial[item.key]), item.unit)} "
                        "hai, kaafi hai",
                    }
                )
                continue
            entry = {
                **entry,
                "qty": left,
                "qty_label": _fmt_qty(left, item.unit),
                "note": f"kul {_fmt_qty(needed, item.unit)} chahiye, ghar me "
                f"{_fmt_qty(float(have_partial[item.key]), item.unit)} hai, "
                "bacha hua hi list me hai",
            }
        elif item.key in have_set:
            removed_have.append({**entry, "reason": "ghar me hai, list se hataya"})
            continue
        (optional if item.optional else shopping).append(entry)
    white_box = [
        f"{recipe.name} {servings} logo ke liye: base recipe "
        f"{recipe.base_servings} logo ki hai, matra {factor:g} guna karke hisaab kiya.",
        "Matra andaza hai, swaad aur bhookh ke hisaab se badal sakti hai.",
    ]
    if removed_have:
        white_box.append(
            "Ghar me hai isliye hataya: " + ", ".join(e["name"] for e in removed_have) + "."
        )
    if removed_excluded:
        white_box.append(
            "Mana/allergy ki wajah se hataya: "
            + ", ".join(e["name"] for e in removed_excluded)
            + " — swaad thoda badal sakta hai."
        )
    if optional:
        white_box.append(
            "Chaaho to wali cheezein alag rakhi hain, bina inke bhi banega: "
            + ", ".join(e["name"] for e in optional)
            + "."
        )
    return {
        "ok": True,
        "dish": recipe.key,
        "dish_name": recipe.name,
        "servings": servings,
        "shopping_list": shopping,
        "optional_list": optional,
        "removed_have_at_home": removed_have,
        "removed_excluded": removed_excluded,
        "white_box": white_box,
        "questions": [
            "Ghar me inme se kuch pehle se hai to bata do, list se hata dunga.",
        ]
        if shopping
        else [],
        "cart_proposal": {
            "requested": bool(cart_requested),
            "items": [e["key"] for e in shopping],
            "requires_confirmation": True,
            "executed": False,
            "note": (
                "Cart me dalna tumhari pakki haan ke baad hi hoga; "
                "kharidna/checkout Vaani kabhi nahi karta, wo tum khud karoge."
            ),
        },
        "honest_note": (
            "Keemat yahan nahi hai; dukaan ke page par asal item/keemat "
            "milegi tabhi dikhaunga, invent kabhi nahi."
        ),
    }


def match_page_offers(plan: dict, offers: list[dict]) -> dict:
    """Shopping list ko page saboot se jodo — bina saboot keemat nahi.

    Offer tabhi gina jata hai jab title + asal number keemat + source
    URL ho. Har cheez ke liye sabse sasta saboot wala option; jo page
    par nahi mila wo saaf "nahi mila" rehta hai. Kul rakam sirf mile
    hue items ki hai aur adhuri ho to adhuri boli jati hai.
    """
    if not plan.get("ok"):
        return {"ok": False, "reason": plan.get("reason", "Plan tayyar nahi hai.")}
    clean = []
    for offer in (offers or [])[:_MAX_OFFERS]:
        title = str(offer.get("title") or "").strip()
        price = offer.get("price")
        source = str(offer.get("source_url") or "").strip()
        if not title or not source.startswith(("https://", "http://")):
            continue
        if not isinstance(price, (int, float, Decimal)) or isinstance(price, bool):
            continue
        try:
            price_dec = Decimal(str(price))
        except Exception:
            continue
        if not price_dec.is_finite() or price_dec <= 0:
            continue
        price_dec = price_dec.quantize(_CENT, rounding=ROUND_HALF_UP)
        clean.append({"title": title, "price": price_dec, "source_url": source})
    matched, missing = [], []
    for entry in plan["shopping_list"]:
        item = _ALL_INGREDIENTS.get(entry["key"])
        aliases = item.aliases if item else (entry["name"].casefold(),)
        hits = [
            offer
            for offer in clean
            if any(_alias_re(alias).search(offer["title"].casefold()) for alias in aliases)
        ]
        if not hits:
            missing.append(
                {
                    "key": entry["key"],
                    "name": entry["name"],
                    "note": "Page par ye cheez nahi mili; keemat invent nahi ki.",
                }
            )
            continue
        best = min(hits, key=lambda o: o["price"])
        matched.append(
            {
                "key": entry["key"],
                "name": entry["name"],
                "qty_label": entry["qty_label"],
                "page_title": best["title"],
                "price": float(best["price"]),
                "source_url": best["source_url"],
                "options_seen": len(hits),
            }
        )
    total = sum((Decimal(str(m["price"])) for m in matched), Decimal("0"))
    return {
        "ok": True,
        "matched": matched,
        "missing": missing,
        "matched_total_inr": float(total.quantize(_CENT)) if matched else None,
        "total_is_partial": bool(missing),
        "honest_note": (
            "Keemat page saboot se hai, badal sakti hai — kharidne se "
            "pehle dukaan par phir check kar lena."
            + (" Kul rakam sirf mili hui cheezon ki hai, poori list ki nahi." if missing else "")
        ),
        "cart_proposal": {
            "items": [m["key"] for m in matched],
            "requires_confirmation": True,
            "executed": False,
            "note": "Cart me dalna pakki haan ke baad hi; kharidna kabhi nahi.",
        },
    }
