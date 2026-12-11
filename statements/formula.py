"""Safe formula language for statement lines. Hand-written tokenizer + recursive-descent parser: NO eval, NO exec,
NO SQL built from the text. Anything outside the grammar is rejected with a FormulaError.

Grammar
    expr    := term (('+' | '-') term)*
    term    := factor (('*' | '/') factor)*
    factor  := '-' factor | NUMBER | '(' expr ')' | LINEREF | FUNC '(' args ')'
    account functions  SOLDE_D, SOLDE_C, SOLDE, MVT_D, MVT_C : args are account prefixes `211` or ranges `211-219`
    generic functions  MAX, MIN, ABS                       : args are expressions

Semantics (documented once, tested): balances are computed per ACCOUNT over the whole fiscal year (opening entry
included, closing entry excluded), then summed:
    SOLDE_D(p..) = sum over matching accounts of max(debit - credit, 0)   (debit balances)
    SOLDE_C(p..) = sum over matching accounts of max(credit - debit, 0)   (credit balances)
    SOLDE(p..)   = sum of (debit - credit)                                (signed, debit positive)
    MVT_D / MVT_C = sum of debits / credits
A prefix `211` matches every account whose code starts with 211; a range `211-219` (same length) matches the
accounts whose first len characters lie between the two bounds, both included.
LINEREF is the code of another line of the same template (upper case letters, digits, underscore).
Every line value is rounded to the cent (ROUND_HALF_UP) after evaluation; references use the rounded value."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MAX_LEN = 2000
MAX_TOKENS = 600
MAX_DEPTH = 40
CENT = Decimal("0.01")
ACCOUNT_FUNCS = ("SOLDE_D", "SOLDE_C", "SOLDE", "MVT_D", "MVT_C")
GENERIC_FUNCS = ("MAX", "MIN", "ABS")
RESERVED = set(ACCOUNT_FUNCS) | set(GENERIC_FUNCS)
CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")

_TOKEN = re.compile(r"\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<id>[A-Za-z_][A-Za-z0-9_]*)|(?P<op>[-+*/(),]))")


class FormulaError(ValueError):
    pass


def tokenize(text):
    if not isinstance(text, str):
        raise FormulaError("Formule invalide.")
    if len(text) > MAX_LEN:
        raise FormulaError(f"Formule trop longue ({MAX_LEN} caractères maximum).")
    tokens, pos = [], 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise FormulaError(f"Caractère non autorisé à la position {pos + 1} : {text[pos:pos + 1]!r}.")
        pos = m.end()
        if m.group("num") is not None:
            tokens.append(("num", m.group("num")))
        elif m.group("id") is not None:
            tokens.append(("id", m.group("id")))
        else:
            tokens.append(("op", m.group("op")))
        if len(tokens) > MAX_TOKENS:
            raise FormulaError("Formule trop complexe.")
    return tokens


class _Parser:
    def __init__(self, tokens):
        self.t, self.i = tokens, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def expect_op(self, op):
        if self.take() != ("op", op):
            raise FormulaError(f"« {op} » attendu.")

    def parse(self):
        if not self.t:
            raise FormulaError("Formule vide.")
        node = self.expr(0)
        if self.i != len(self.t):
            raise FormulaError(f"Élément inattendu : {self.peek()[1]!r}.")
        return node

    def expr(self, depth):
        if depth > MAX_DEPTH:
            raise FormulaError("Parenthèses imbriquées trop profondément.")
        node = self.term(depth)
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            node = ("bin", op, node, self.term(depth))
        return node

    def term(self, depth):
        node = self.factor(depth)
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            node = ("bin", op, node, self.factor(depth))
        return node

    def factor(self, depth):
        if depth > MAX_DEPTH:
            raise FormulaError("Formule trop profondément imbriquée.")
        kind, val = self.take()
        if kind is None:
            raise FormulaError("Fin de formule inattendue.")
        if kind == "op" and val == "-":
            return ("neg", self.factor(depth + 1))
        if kind == "op" and val == "(":
            node = self.expr(depth + 1)
            self.expect_op(")")
            return node
        if kind == "num":
            try:
                return ("num", Decimal(val))
            except InvalidOperation:
                raise FormulaError(f"Nombre invalide : {val}.")
        if kind == "id":
            if self.peek() == ("op", "("):
                return self.call(val, depth)
            if val in RESERVED:
                raise FormulaError(f"{val} est une fonction : utilisez {val}(...).")
            if not CODE_RE.match(val):
                raise FormulaError(f"Référence de ligne invalide : {val} (majuscules, chiffres et _ uniquement).")
            return ("ref", val)
        raise FormulaError(f"Élément inattendu : {val!r}.")

    def call(self, name, depth):
        if name not in RESERVED:
            raise FormulaError(f"Fonction inconnue : {name}.")
        self.expect_op("(")
        args = []
        if name in ACCOUNT_FUNCS:
            while True:
                args.append(self.account_spec())
                if self.peek() == ("op", ","):
                    self.take()
                    continue
                break
            self.expect_op(")")
            return ("acc", name, tuple(args))
        while True:
            args.append(self.expr(depth + 1))
            if self.peek() == ("op", ","):
                self.take()
                continue
            break
        self.expect_op(")")
        if name == "ABS" and len(args) != 1:
            raise FormulaError("ABS attend un seul argument.")
        return ("fn", name, tuple(args))

    def account_spec(self):
        kind, lo = self.take()
        if kind != "num" or not lo.isdigit() or len(lo) > 10:
            raise FormulaError("Préfixe de compte attendu (chiffres, ex. 211 ou 211-219).")
        if self.peek() == ("op", "-"):
            self.take()
            kind2, hi = self.take()
            if kind2 != "num" or not hi.isdigit() or len(hi) != len(lo):
                raise FormulaError("Une plage de comptes se note 211-219 (bornes de même longueur).")
            if hi < lo:
                raise FormulaError(f"Plage de comptes inversée : {lo}-{hi}.")
            return (lo, hi)
        return (lo, lo)


def parse(text):
    return _Parser(tokenize(text)).parse()


def walk(node):
    yield node
    if node[0] == "bin":
        yield from walk(node[2])
        yield from walk(node[3])
    elif node[0] == "neg":
        yield from walk(node[1])
    elif node[0] == "fn":
        for a in node[2]:
            yield from walk(a)


def refs_of(node):
    return {n[1] for n in walk(node) if n[0] == "ref"}


def account_specs_of(node):
    """[(function, (lo, hi)), ...] of the account functions used by the formula."""
    out = []
    for n in walk(node):
        if n[0] == "acc":
            out.extend((n[1], spec) for spec in n[2])
    return out


def spec_matches(spec, code):
    lo, hi = spec
    n = len(lo)
    return len(code) >= n and lo <= code[:n] <= hi


def evaluate(node, *, resolve_ref, account_value):
    """resolve_ref(name) -> Decimal; account_value(func, specs) -> Decimal."""
    def ev(n):
        k = n[0]
        if k == "num":
            return n[1]
        if k == "neg":
            return -ev(n[1])
        if k == "ref":
            return resolve_ref(n[1])
        if k == "acc":
            return account_value(n[1], n[2])
        if k == "fn":
            vals = [ev(a) for a in n[2]]
            return {"MAX": max, "MIN": min}[n[1]](vals) if n[1] != "ABS" else abs(vals[0])
        a, b = ev(n[2]), ev(n[3])
        if n[1] == "+":
            return a + b
        if n[1] == "-":
            return a - b
        if n[1] == "*":
            return a * b
        if b == 0:
            raise FormulaError("Division par zéro.")
        return a / b
    return ev(node)


def round_cents(v):
    return v.quantize(CENT, rounding=ROUND_HALF_UP)
