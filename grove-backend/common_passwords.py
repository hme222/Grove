"""A short built-in list of the passwords people pick most, used to refuse them for new passwords.

Nothing leaves the server: this is a plain lookup, with no outside service. It is a guard against the worst
choices, not a strength meter. A password is refused when, ignoring capital letters and any digits or
symbols added at the end, it is one of these.
"""
import re

_COMMON = frozenset("""
password passw0rd p4ssword pass word1 welcome welcome1 letmein login admin administrator root user guest
qwerty qwertyuiop qwertyui asdfgh asdfghjkl zxcvbn zxcvbnm azerty 1qaz2wsx qazwsx
iloveyou ilovegod ilovemom ilovedad loveyou lovely sunshine princess flower flowers
monkey dragon master shadow superman batman football baseball soccer hockey basketball
abc abcd abcde abcdef abc123 trustno1 whatever freedom starwars pokemon cheese cookie
secret computer internet michael jessica jennifer ashley daniel charlie hannah
plant plants garden grove floragrove monstera
changeme default test testing hello hello123 iloveu
""".split())


def is_common(password: str) -> bool:
    folded = password.strip().lower()
    if folded in _COMMON:
        return True
    base = re.sub(r"[\d\W_]+$", "", folded)   # "Password1!" -> "password"
    if base in _COMMON:
        return True
    return bool(folded) and (folded.isdigit() and (len(set(folded)) <= 2 or folded in "01234567890123456789" or folded in "98765432109876543210"))
