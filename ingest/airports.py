"""Polish departure airports: IATA -> (name, genitive as in "z Katowic"). Unknown codes show as IATA."""

POLISH_AIRPORTS = {
    "BZG": ("Bydgoszcz", "Bydgoszczy"),
    "GDN": ("Gdańsk", "Gdańska"),
    "IEG": ("Zielona Góra", "Zielonej Góry"),
    "KRK": ("Kraków", "Krakowa"),
    "KTW": ("Katowice", "Katowic"),
    "LCJ": ("Łódź", "Łodzi"),
    "LUZ": ("Lublin", "Lublina"),
    "OSZ": ("Koszalin", "Koszalina"),
    "POZ": ("Poznań", "Poznania"),
    "RDO": ("Radom", "Radomia"),
    "RZE": ("Rzeszów", "Rzeszowa"),
    "SZY": ("Olsztyn-Mazury", "Olsztyna-Mazur"),
    "SZZ": ("Szczecin", "Szczecina"),
    "WAW": ("Warszawa", "Warszawy"),
    "WMI": ("Warszawa-Modlin", "Warszawy-Modlina"),
    "WRO": ("Wrocław", "Wrocławia"),
}
