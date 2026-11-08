"""Curated genres for the search filter (FR-2, docs/search-design.md §6.1).

A book gets a genre when one of its subjects contains an include pattern as a whole word
or phrase, and that same subject contains none of the genre's exclude patterns.
Computed at import and stored in `book.genres`.
"""

import re

# key: (label, include patterns, exclude patterns)
GENRES = {
    "fantasy": ("Fantasy", ["fantasy", "magic", "dragons", "wizards"], []),
    "science-fiction": ("Science fiction", ["science fiction", "dystopias", "space flight"], []),
    "mystery": ("Mystery & detective", ["mystery", "detective"], []),
    "thriller": ("Thriller & suspense", ["thriller", "thrillers", "suspense"], []),
    "romance": ("Romance", ["romance", "love stories"], []),
    "historical-fiction": ("Historical fiction", ["historical fiction", "fiction, historical"], []),
    "horror": ("Horror", ["horror", "ghost stories"], []),
    "humor": ("Humor", ["humorous", "humor"], []),
    "children": ("Children's", ["children's", "juvenile"], ["young adult"]),
    "young-adult": ("Young adult", ["young adult"], []),
    "comics": ("Comics & graphic novels", ["comic", "comics", "graphic novel", "graphic novels"], []),
    "classics": ("Classics & literature", ["classics", "english literature", "american literature"], []),
    "biography": ("Biography & memoir", ["biography", "autobiography", "memoir", "memoirs"], []),
    "history": ("History", ["history"], ["fiction", "criticism", "natural history"]),
    "science": (
        "Science & nature",
        ["science", "nature", "natural history", "physics", "biology"],
        ["science fiction", "political science", "social science", "military"],
    ),
    # "(psychology)" qualifiers ("loss (psychology)") are theme tags on novels, not self-help.
    "self-help": ("Self-help & psychology", ["self-help", "psychology", "success"], ["(psychology)"]),
    "business": ("Business & economics", ["business", "economics", "management", "finance"], []),
    "philosophy-religion": ("Philosophy & religion", ["philosophy", "religion", "christianity"], []),
    "poetry-drama": ("Poetry & drama", ["poetry", "drama", "plays"], []),
    "arts-hobbies": ("Cooking, art & hobbies", ["cooking", "art", "music", "crafts"], ["military"]),
}


def _pattern(words):
    return re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, words)) + r")(?![\w-])") if words else None


_COMPILED = {key: (_pattern(inc), _pattern(exc)) for key, (_, inc, exc) in GENRES.items()}


def genres_for(subjects):
    """Genre keys for a book's (lowercased) subjects, in GENRES order."""
    found = []
    for key, (include, exclude) in _COMPILED.items():
        if any(include.search(s) and not (exclude and exclude.search(s)) for s in subjects):
            found.append(key)
    return found
